import { describe, expect, it } from 'vitest';
import { DEFAULTS, readSettings } from '../src/core/settings';

describe('settings', () => {
  it('defaults to the jarvis persona', () => {
    expect(DEFAULTS.persona).toBe('jarvis');
    expect(readSettings(null, false).persona).toBe('jarvis');
  });

  it('accepts known personas and rejects edited ones', () => {
    expect(readSettings(JSON.stringify({ persona: 'deadpool' }), false).persona).toBe('deadpool');
    expect(readSettings(JSON.stringify({ persona: 'clown' }), false).persona).toBe('jarvis');
    expect(readSettings('not json', false).persona).toBe('jarvis');
  });
});
