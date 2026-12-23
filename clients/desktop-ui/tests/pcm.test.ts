import { describe, expect, it } from 'vitest';
import { encodePcm16 } from '../src/platform/pcm';

const decode = (b64: string) => Uint8Array.from(atob(b64), c => c.charCodeAt(0));
const s16 = (b: Uint8Array, i: number) => ((b[i] | (b[i + 1] << 8)) << 16) >> 16;

describe('pcm', () => {
  it('encodes silence as zero bytes', () => {
    const { base64, samples } = encodePcm16([new Float32Array(4)]);
    expect(samples).toBe(4);
    expect([...decode(base64)]).toEqual([0, 0, 0, 0, 0, 0, 0, 0]);
  });

  it('clips and scales full scale to s16le', () => {
    const { base64 } = encodePcm16([new Float32Array([1, -1, 2, -2])]);
    const b = decode(base64);
    expect(b.length).toBe(8);
    expect(s16(b, 0)).toBe(0x7fff);
    expect(s16(b, 2)).toBe(-0x8000);
    expect(s16(b, 4)).toBe(0x7fff);   // 2 clips to 1
    expect(s16(b, 6)).toBe(-0x8000);
  });

  it('joins chunks in order', () => {
    const { base64, samples } = encodePcm16([new Float32Array([0.5]), new Float32Array([-0.5])]);
    expect(samples).toBe(2);
    const b = decode(base64);
    expect(b.length).toBe(4);
    expect(s16(b, 0)).toBe(0x4000);
    expect(s16(b, 2)).toBe(-0x4000);
  });
});
