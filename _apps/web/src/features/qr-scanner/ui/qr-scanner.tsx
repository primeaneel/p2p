"use client";

import { Button, Input, Label } from "@p2p/ui";
import { Camera, CameraOff, ImageUp } from "lucide-react";
import * as React from "react";
import { useTranslation } from "react-i18next";

interface BarcodeDetectorResult {
  rawValue?: string;
}

interface BarcodeDetectorInstance {
  detect(source: ImageBitmapSource): Promise<BarcodeDetectorResult[]>;
}

type BarcodeDetectorConstructor = new (options?: { formats?: string[] }) => BarcodeDetectorInstance;

export interface QrScannerProps {
  value: string;
  onChange: (value: string) => void;
  onDetected?: (value: string) => void;
}

function getBarcodeDetector(): BarcodeDetectorConstructor | null {
  if (typeof window === "undefined") return null;
  const ctor = (window as unknown as { BarcodeDetector?: BarcodeDetectorConstructor })
    .BarcodeDetector;
  return typeof ctor === "function" ? ctor : null;
}

/** Minimal QR input with optional camera scan and image file decoding via BarcodeDetector. */
export function QrScanner({ value, onChange, onDetected }: QrScannerProps) {
  const { t } = useTranslation();
  const videoRef = React.useRef<HTMLVideoElement | null>(null);
  const streamRef = React.useRef<MediaStream | null>(null);
  const fileInputRef = React.useRef<HTMLInputElement | null>(null);
  const [scanning, setScanning] = React.useState(false);
  const [scanError, setScanError] = React.useState<string | null>(null);

  const stopCamera = React.useCallback(() => {
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        track.stop();
      }
      streamRef.current = null;
    }
    setScanning(false);
  }, []);

  React.useEffect(() => stopCamera, [stopCamera]);

  const handleDetected = React.useCallback(
    (payload: string) => {
      onChange(payload);
      onDetected?.(payload);
      setScanError(null);
      stopCamera();
    },
    [onChange, onDetected, stopCamera],
  );

  const startCamera = React.useCallback(async () => {
    setScanError(null);
    const Detector = getBarcodeDetector();
    if (!Detector) {
      setScanError(t("user.qrScannerUnsupported"));
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      setScanError(t("user.qrCameraUnavailable"));
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment" },
      });
      streamRef.current = stream;
      setScanning(true);
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play();
      }
      const detector = new Detector({ formats: ["qr_code"] });
      const scanFrame = async () => {
        if (!streamRef.current || !videoRef.current) return;
        try {
          const codes = await detector.detect(videoRef.current);
          const first = codes[0]?.rawValue?.trim();
          if (first) {
            handleDetected(first);
            return;
          }
        } catch {
          // ignore transient frame read errors
        }
        if (streamRef.current) {
          window.requestAnimationFrame(() => {
            void scanFrame();
          });
        }
      };
      window.requestAnimationFrame(() => {
        void scanFrame();
      });
    } catch {
      stopCamera();
      setScanError(t("user.qrCameraUnavailable"));
    }
  }, [handleDetected, stopCamera, t]);

  const handleFileUpload = React.useCallback(
    async (e: React.ChangeEvent<HTMLInputElement>) => {
      const file = e.target.files?.[0];
      e.target.value = "";
      if (!file) return;
      setScanError(null);
      const Detector = getBarcodeDetector();
      if (!Detector) {
        setScanError(t("user.qrScannerUnsupported"));
        return;
      }
      try {
        const bitmap = await createImageBitmap(file);
        const detector = new Detector({ formats: ["qr_code"] });
        const codes = await detector.detect(bitmap);
        bitmap.close();
        const first = codes[0]?.rawValue?.trim();
        if (first) {
          handleDetected(first);
        } else {
          setScanError(t("user.qrNotFoundInImage"));
        }
      } catch {
        setScanError(t("user.qrNotFoundInImage"));
      }
    },
    [handleDetected, t],
  );

  return (
    <div className="space-y-3">
      <div className="space-y-1.5">
        <Label htmlFor="qr-payload">{t("user.qrPayload")}</Label>
        <Input
          id="qr-payload"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder="https://qr.nspk.ru/..."
        />
      </div>

      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          size="sm"
          variant={scanning ? "destructive" : "secondary"}
          onClick={scanning ? stopCamera : () => void startCamera()}
        >
          {scanning ? <CameraOff className="size-4" /> : <Camera className="size-4" />}
          {scanning ? t("user.stopCamera") : t("user.scanCamera")}
        </Button>

        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => fileInputRef.current?.click()}
        >
          <ImageUp className="size-4" />
          {t("user.uploadQrImage")}
        </Button>

        <input
          ref={fileInputRef}
          type="file"
          accept="image/*"
          className="hidden"
          onChange={(e) => void handleFileUpload(e)}
        />
      </div>

      {scanning ? (
        <div className="overflow-hidden rounded-control border border-glass-border bg-black/50">
          <video ref={videoRef} className="aspect-video w-full object-cover" muted playsInline />
        </div>
      ) : null}

      {scanError ? <p className="text-xs text-destructive">{scanError}</p> : null}
    </div>
  );
}
