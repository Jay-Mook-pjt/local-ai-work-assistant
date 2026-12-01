"use client";

import { useRef, useState } from "react";
import { Icon } from "@/components/common/Icon";
import { cx } from "@/components/common/ui";
import { ACCEPT_ATTR, MAX_UPLOAD_MB, validateAudioFile } from "@/lib/audioValidation";
import { formatBytes, formatDuration } from "@/lib/format";

export function AudioDropzone({
  file,
  duration,
  error,
  onSelect,
  onClear,
}: {
  file: File | null;
  duration: number | null;
  error?: string;
  onSelect: (file: File, error: string | null) => void;
  onClear: () => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);

  const pick = (f: File | undefined) => {
    if (!f) return;
    const v = validateAudioFile(f);
    onSelect(f, v.ok ? null : v.error);
  };

  if (file && !error) {
    return (
      <div className="flex items-center gap-3 rounded-lg border border-border bg-surface-muted px-4 py-3">
        <div className="rounded-lg bg-primary-subtle p-2 text-primary">
          <Icon name="audio" className="h-5 w-5" />
        </div>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium">{file.name}</p>
          <p className="muted text-xs">
            {formatBytes(file.size)} · 길이 {duration != null ? formatDuration(duration) : "확인 불가"}
          </p>
        </div>
        <button type="button" onClick={onClear} className="rounded-lg p-1.5 text-muted-foreground hover:bg-surface-muted" aria-label="파일 제거">
          <Icon name="x" className="h-4 w-4" />
        </button>
      </div>
    );
  }

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setDrag(true);
      }}
      onDragLeave={() => setDrag(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDrag(false);
        pick(e.dataTransfer.files[0]);
      }}
      onClick={() => input.current?.click()}
      onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current?.click()}
      role="button"
      tabIndex={0}
      className={cx(
        "flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed px-6 py-8 text-center transition-colors",
        drag
          ? "border-primary bg-primary-subtle"
          : error
            ? "border-danger/30"
            : "border-border-strong hover:border-primary hover:bg-surface-muted",
      )}
    >
      <Icon name="upload" className="h-7 w-7 text-muted-foreground" />
      <p className="text-sm font-medium">음성 파일을 끌어다 놓거나 클릭해서 선택</p>
      <p className="muted text-xs">MP3 · WAV · M4A · MP4 (오디오 추출) · 최대 {MAX_UPLOAD_MB}MB</p>
      <input
        ref={input}
        type="file"
        accept={ACCEPT_ATTR}
        className="hidden"
        onChange={(e) => {
          pick(e.target.files?.[0]);
          e.target.value = "";
        }}
      />
    </div>
  );
}
