/**
 * Lightweight, zero-dependency ISO/IEC 18004 QR Code (Byte mode, ECC Level L, Versions 1-10)
 * for rendering TOTP provisioning URIs locally without external network calls.
 */

const GF_EXP = new Uint8Array(512);
const GF_LOG = new Uint8Array(256);

(() => {
  let x = 1;
  for (let i = 0; i < 255; i += 1) {
    GF_EXP[i] = x;
    GF_LOG[x] = i;
    x <<= 1;
    if (x & 0x100) {
      x ^= 0x11d;
    }
  }
  for (let i = 255; i < 512; i += 1) {
    GF_EXP[i] = GF_EXP[i - 255];
  }
})();

function gfMul(a: number, b: number): number {
  if (a === 0 || b === 0) return 0;
  return GF_EXP[GF_LOG[a] + GF_LOG[b]];
}

function rsGeneratorPoly(ecLen: number): Uint8Array {
  let poly = new Uint8Array([1]);
  for (let i = 0; i < ecLen; i += 1) {
    const next = new Uint8Array(poly.length + 1);
    const factor = GF_EXP[i];
    for (let j = 0; j < poly.length; j += 1) {
      next[j] ^= poly[j];
      next[j + 1] ^= gfMul(poly[j], factor);
    }
    poly = next;
  }
  return poly;
}

function rsEncode(data: Uint8Array, ecLen: number): Uint8Array {
  const gen = rsGeneratorPoly(ecLen);
  const res = new Uint8Array(data.length + ecLen);
  res.set(data);
  for (let i = 0; i < data.length; i += 1) {
    const coef = res[i];
    if (coef !== 0) {
      for (let j = 0; j < gen.length; j += 1) {
        res[i + j] ^= gfMul(gen[j], coef);
      }
    }
  }
  return res.slice(data.length);
}

interface VersionSpec {
  version: number;
  totalCodewords: number;
  ecPerBlock: number;
  blocks: [number, number][];
  alignment: number[];
}

// ECC Level L specifications for Versions 1-10
const VERSION_SPECS: VersionSpec[] = [
  { version: 1, totalCodewords: 26, ecPerBlock: 7, blocks: [[1, 19]], alignment: [] },
  { version: 2, totalCodewords: 44, ecPerBlock: 10, blocks: [[1, 34]], alignment: [6, 18] },
  { version: 3, totalCodewords: 70, ecPerBlock: 15, blocks: [[1, 55]], alignment: [6, 22] },
  { version: 4, totalCodewords: 100, ecPerBlock: 20, blocks: [[1, 80]], alignment: [6, 26] },
  { version: 5, totalCodewords: 134, ecPerBlock: 26, blocks: [[1, 108]], alignment: [6, 30] },
  { version: 6, totalCodewords: 172, ecPerBlock: 18, blocks: [[2, 68]], alignment: [6, 34] },
  { version: 7, totalCodewords: 196, ecPerBlock: 20, blocks: [[2, 78]], alignment: [6, 22, 38] },
  { version: 8, totalCodewords: 242, ecPerBlock: 24, blocks: [[2, 97]], alignment: [6, 24, 42] },
  { version: 9, totalCodewords: 292, ecPerBlock: 30, blocks: [[2, 116]], alignment: [6, 26, 46] },
  {
    version: 10,
    totalCodewords: 346,
    ecPerBlock: 18,
    blocks: [
      [2, 68],
      [2, 69],
    ],
    alignment: [6, 28, 50],
  },
];

function selectVersion(byteLength: number): VersionSpec {
  for (const spec of VERSION_SPECS) {
    const dataCodewords = spec.blocks.reduce((sum, [count, size]) => sum + count * size, 0);
    const headerBits = spec.version <= 9 ? 12 : 20; // 4-bit mode + 8/16-bit length
    const maxBytes = Math.floor((dataCodewords * 8 - headerBits) / 8);
    if (byteLength <= maxBytes) {
      return spec;
    }
  }
  throw new Error("Input too long for QR versions 1-10");
}

function encodeData(bytes: Uint8Array, spec: VersionSpec): Uint8Array {
  const dataCodewords = spec.blocks.reduce((sum, [count, size]) => sum + count * size, 0);
  const bits: number[] = [];
  const pushBits = (val: number, len: number) => {
    for (let i = len - 1; i >= 0; i -= 1) {
      bits.push((val >> i) & 1);
    }
  };

  // Byte mode indicator (0100)
  pushBits(0b0100, 4);
  pushBits(bytes.length, spec.version <= 9 ? 8 : 16);
  for (const b of bytes) {
    pushBits(b, 8);
  }

  const totalBits = dataCodewords * 8;
  const terminator = Math.min(4, totalBits - bits.length);
  pushBits(0, terminator);
  while (bits.length % 8 !== 0) {
    bits.push(0);
  }

  const codewords = new Uint8Array(dataCodewords);
  for (let i = 0; i < bits.length / 8; i += 1) {
    let byte = 0;
    for (let b = 0; b < 8; b += 1) {
      byte = (byte << 1) | bits[i * 8 + b];
    }
    codewords[i] = byte;
  }

  const padBytes = [0xec, 0x11];
  let padIdx = 0;
  for (let i = bits.length / 8; i < dataCodewords; i += 1) {
    codewords[i] = padBytes[padIdx % 2];
    padIdx += 1;
  }

  // Split into blocks & compute RS ECC
  const dataBlocks: Uint8Array[] = [];
  const ecBlocks: Uint8Array[] = [];
  let offset = 0;
  for (const [count, size] of spec.blocks) {
    for (let i = 0; i < count; i += 1) {
      const block = codewords.slice(offset, offset + size);
      offset += size;
      dataBlocks.push(block);
      ecBlocks.push(rsEncode(block, spec.ecPerBlock));
    }
  }

  const finalCodewords: number[] = [];
  const maxDataLen = Math.max(...dataBlocks.map((b) => b.length));
  for (let i = 0; i < maxDataLen; i += 1) {
    for (const block of dataBlocks) {
      if (i < block.length) finalCodewords.push(block[i]);
    }
  }
  for (let i = 0; i < spec.ecPerBlock; i += 1) {
    for (const block of ecBlocks) {
      finalCodewords.push(block[i]);
    }
  }

  return new Uint8Array(finalCodewords);
}

export function generateQrMatrix(text: string): boolean[][] {
  const bytes = new TextEncoder().encode(text);
  const spec = selectVersion(bytes.length);
  const size = spec.version * 4 + 17;
  const matrix: (boolean | null)[][] = Array.from({ length: size }, () =>
    Array<boolean | null>(size).fill(null),
  );
  const reserved: boolean[][] = Array.from({ length: size }, () =>
    Array<boolean>(size).fill(false),
  );

  const setModule = (r: number, c: number, val: boolean, lock = true) => {
    if (r < 0 || r >= size || c < 0 || c >= size) return;
    matrix[r][c] = val;
    if (lock) reserved[r][c] = true;
  };

  const drawFinder = (r0: number, c0: number) => {
    for (let dr = -1; dr <= 7; dr += 1) {
      for (let dc = -1; dc <= 7; dc += 1) {
        const r = r0 + dr;
        const c = c0 + dc;
        if (r < 0 || r >= size || c < 0 || c >= size) continue;
        const inOuter = dr >= 0 && dr <= 6 && dc >= 0 && dc <= 6;
        const onBorder = dr === 0 || dr === 6 || dc === 0 || dc === 6;
        const inCenter = dr >= 2 && dr <= 4 && dc >= 2 && dc <= 4;
        setModule(r, c, inOuter && (onBorder || inCenter));
      }
    }
  };

  drawFinder(0, 0);
  drawFinder(0, size - 7);
  drawFinder(size - 7, 0);

  // Timing patterns
  for (let i = 8; i < size - 8; i += 1) {
    setModule(6, i, i % 2 === 0);
    setModule(i, 6, i % 2 === 0);
  }

  // Alignment patterns
  for (const r of spec.alignment) {
    for (const c of spec.alignment) {
      if (reserved[r][c]) continue;
      for (let dr = -2; dr <= 2; dr += 1) {
        for (let dc = -2; dc <= 2; dc += 1) {
          const val = Math.abs(dr) === 2 || Math.abs(dc) === 2 || (dr === 0 && dc === 0);
          setModule(r + dr, c + dc, val);
        }
      }
    }
  }

  // Dark module
  setModule(4 * spec.version + 9, 8, true);

  // Reserve format info areas
  for (let i = 0; i < 9; i += 1) {
    if (!reserved[8][i]) reserved[8][i] = true;
    if (!reserved[i][8]) reserved[i][8] = true;
  }
  for (let i = size - 8; i < size; i += 1) {
    reserved[8][i] = true;
    reserved[i][8] = true;
  }

  // Version info for >= 7
  if (spec.version >= 7) {
    let vBits = spec.version << 12;
    let rem = vBits;
    for (let i = 17; i >= 12; i -= 1) {
      if ((rem >> i) & 1) rem ^= 0x1f25 << (i - 12);
    }
    vBits |= rem;
    for (let i = 0; i < 18; i += 1) {
      const bit = ((vBits >> i) & 1) === 1;
      const a = Math.floor(i / 3);
      const b = size - 11 + (i % 3);
      setModule(a, b, bit);
      setModule(b, a, bit);
    }
  }

  // Place data bits (mask 0: (r + c) % 2 === 0)
  const codewords = encodeData(bytes, spec);
  let bitIdx = 0;
  const totalDataBits = codewords.length * 8;
  let upward = true;

  for (let col = size - 1; col > 0; col -= 2) {
    if (col === 6) col -= 1;
    for (let rowStep = 0; rowStep < size; rowStep += 1) {
      const r = upward ? size - 1 - rowStep : rowStep;
      for (let dc = 0; dc < 2; dc += 1) {
        const c = col - dc;
        if (reserved[r][c]) continue;
        let bit = false;
        if (bitIdx < totalDataBits) {
          bit = ((codewords[bitIdx >> 3] >> (7 - (bitIdx & 7))) & 1) === 1;
          bitIdx += 1;
        }
        const masked = (r + c) % 2 === 0 ? !bit : bit;
        matrix[r][c] = masked;
      }
    }
    upward = !upward;
  }

  // Format info for ECC Level L (01) + Mask 0 (000) => 0b01000 => BCH + XOR 0x5412 = 0x77c4
  const formatBits = 0x77c4;
  for (let i = 0; i < 15; i += 1) {
    const bit = ((formatBits >> i) & 1) === 1;
    // Horizontal
    if (i < 6) setModule(8, i, bit, false);
    else if (i < 8) setModule(8, i + 1, bit, false);
    else setModule(8, size - 15 + i, bit, false);

    // Vertical
    if (i < 8) setModule(size - 1 - i, 8, bit, false);
    else if (i < 9) setModule(15 - i, 8, bit, false);
    else setModule(14 - i, 8, bit, false);
  }

  return matrix.map((row) => row.map((cell) => Boolean(cell)));
}
