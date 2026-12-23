/** Encodes captured audio as 16-bit little-endian PCM in base64 — what the voice service transcribes. */
export function encodePcm16(chunks: Float32Array[]): { base64: string; samples: number } {
  let n = 0;
  for (const c of chunks) n += c.length;
  const bytes = new Uint8Array(n * 2);
  let o = 0;
  for (const c of chunks) for (const raw of c) {
    const s = Math.max(-1, Math.min(1, raw));
    const v = Math.round(s < 0 ? s * 0x8000 : s * 0x7fff);
    bytes[o++] = v & 0xff;
    bytes[o++] = (v >> 8) & 0xff;
  }
  let bin = '';
  const STEP = 0x8000;
  for (let i = 0; i < bytes.length; i += STEP) bin += String.fromCharCode(...bytes.subarray(i, i + STEP));
  return { base64: btoa(bin), samples: n };
}
