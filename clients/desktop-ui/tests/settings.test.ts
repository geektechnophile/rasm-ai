import { describe, expect, it } from 'vitest';
import { DEFAULTS, readSettings } from '../src/core/settings';
import { VOICES } from '../src/core/protocol';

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

  it('defaults to the classic voice', () => {
    expect(DEFAULTS.voiceId).toBe('en_male_michael');
    expect(readSettings(null, false).voiceId).toBe('en_male_michael');
  });

  it('accepts known voices and rejects edited ones', () => {
    expect(readSettings(JSON.stringify({ voiceId: 'hi_warm' }), false).voiceId).toBe('hi_warm');
    expect(readSettings(JSON.stringify({ voiceId: 'te_calm' }), false).voiceId).toBe('te_calm');
    expect(readSettings(JSON.stringify({ voiceId: 'robot' }), false).voiceId).toBe('en_male_michael');
  });

  it('keeps the voice catalog in sync with services/voice/voices.py', () => {
    // the same list as UI_IDS in tests/test_voice_catalog.py — change both sides together
    expect([...VOICES]).toEqual(['en_male_michael', 'en_in_warm', 'en_in_bright', 'en_in_calm',
      'hi_warm', 'hi_bright', 'hi_calm', 'te_warm', 'te_bright', 'te_calm']);
  });
});
