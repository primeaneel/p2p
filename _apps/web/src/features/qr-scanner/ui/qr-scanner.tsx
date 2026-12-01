"use client";

import { Alert, Button } from "@p2p/ui";
import { Camera, ImageUp, X } from "lucide-react";
import * as React from "react";
import { useTranslation } from "react-i18next";

interface DetectedBarcode {
  rawValue?: string;
}

interface BarcodeDetectorInstance {
  detect: (source: ImageBitmapSource) => Promise<DetectedBarcode[]>;
}

interface BarcodeDetectorConstructor {
  new (options?: { formats?: string[] }): BarcodeDetectorInstance;
}

function getBarcodeDetector(): BarcodeDetectorConstructor | null {
  if (typeof window === "undefined") return null;
  const ctor = (window as unknown as { BarcodeDetector?: BarcodeDetectorConstructor })
    .BarcodeDetector;
  return typeof ctor === "function" ? ctor : null;
}

function subscribeNoop() {
  return () => {};
}

export interface QrScannerProps {
  onDetected: (payload: string) => void;
}

export function QrScanner({ onDetected }: QrScannerProps) {
  const { t } = useTranslation();
  const [cameraActive, setCameraActive] = React.useState(false);
  const [scanError, setScanError] = React.useState<string | null>(null);
  const videoRef = React.useRef<HTMLVideoElement | null>(null);
  const streamRef = React.useRef<MediaStream | null>(null);
  const fileInputRef = React.useRef<HTMLInputElement | null>(null);

  const isBarcodeDetectorSupported = React.useSyncExternalStore(
    subscribeNoop,
    () => getBarcodeDetector() !== null,
    () => false,
  );

  const stopCamera = React.useCallback(() => {
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        track.stop();
      }
      streamRef.current = null;
    }
    setCameraActive(false);
  }, []);

  React.useEffect(() => {
    return () => {
      stopCamera();
    };
  }, [stopCamera]);

  React.useEffect(() => {
    if (!cameraActive || !videoRef.current) return;
    const Detector = getBarcodeDetector();
    if (!Detector) return;

    const detector = new Detector({ formats: ["qr_code"] });
    let cancelled = false;
    let timerId: number | null = null;

    const scanFrame = async () => {
      if (cancelled || !videoRef.current) return;
      if (videoRef.current.readyState >= 2) {
        try {
          const barcodes = await detector.detect(videoRef.current);
          const value = barcodes.find((b) => b.rawValue)?.rawValue;
          if (value) {
            onDetected(value);
            stopCamera();
            return;
          }
        } catch {
          // Ignore transient frame decode errors while scanning
        }
      }
      timerId = window.setTimeout(() => {
        void scanFrame();
      }, 300);
    };

    void scanFrame();

    return () => {
      cancelled = true;
      if (timerId !== null) {
        window.clearTimeout(timerId);
      }
    };
  }, [cameraActive, onDetected, stopCamera]);

  const handleStartCamera = async () => {
    setScanError(null);
    if (!isBarcodeDetectorSupported) {
      setScanError(t("user.qrScannerUnsupported"));
      return;
    }
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      setScanError(t("user.qrCameraUnavailable"));
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment" },
      });
      streamRef.current = stream;
      setCameraActive(true);
      requestAnimationFrame(() => {
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          void videoRef.current.play();
        }
      });
    } catch {
      setScanError(t("user.qrCameraUnavailable"));
    }
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    setScanError(null);
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;

    const Detector = getBarcodeDetector();
    if (!Detector) {
      setScanError(t("user.qrScannerUnsupported"));
      return;
    }

    try {
      const bitmap = await createImageBitmap(file);
      const detector = new Detector({ formats: ["qr_code"] });
      const barcodes = await detector.detect(bitmap);
      bitmap.close();
      const value = barcodes.find((b) => b.rawValue)?.rawValue;
      if (value) {
        onDetected(value);
      } else {
        setScanError(t("user.qrNotFoundInImage"));
      }
    } catch {
      setScanError(t("user.qrNotFoundInImage"));
    }
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        {!cameraActive ? (
          <Button type="button" variant="glass" size="sm" onClick={() => void handleStartCamera()}>
            <Camera className="mr-1.5 h-4 w-4" />
            {t("user.scanCamera")}
          </Button>
        ) : (
          <Button type="button" variant="outline" size="sm" onClick={stopCamera}>
            <X className="mr-1.5 h-4 w-4" />
            {t("user.stopCamera")}
          </Button>
        )}

        <Button
          type="button"
          variant="glass"
          size="sm"
          onClick={() => fileInputRef.current?.click()}
        >
          <ImageUp className="mr-1.5 h-4 w-4" />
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

      {cameraActive && (
        <div className="overflow-hidden rounded-xl border border-white/15 bg-black/50">
          <video ref={videoRef} muted playsInline className="max-h-64 w-full object-cover" />
        </div>
      )}

      {scanError && <Alert variant="destructive">{scanError}</Alert>}
    </div>
  );
}
