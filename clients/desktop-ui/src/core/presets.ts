import type { Emotion, Gesture } from './protocol';
import type { V3 } from './math';
import type { Morphs } from './lipsync';
const b = (n: string, v: number): Morphs => ({ [n + 'L']: v, [n + 'R']: v });
export interface EmotionPreset { face: Morphs; body: Record<string, V3>; energy: number }
/** Full-strength presets; intensity scales them. Lip shapes are kept small so speech stays readable. */
export const EMOTION: Record<Emotion, EmotionPreset> = {
  neutral: { face: {}, body: {}, energy: 1 },
  happy: { face: { ...b('mouthSmile', .62), ...b('cheekSquint', .5), ...b('eyeSquint', .28), browInnerUp: .12, ...b('browOuterUp', .15) }, body: { chest: [-3, 0, 0], head: [-2, 0, 4] }, energy: 1.15 },
  sad: { face: { browInnerUp: .95, ...b('mouthFrown', .6), ...b('eyeSquint', .22), ...b('eyeLookDown', .15), mouthShrugLower: .25 }, body: { spine: [4, 0, 0], chest: [6, 0, 0], neck: [6, 0, 0], head: [5, 0, -4], shoulder_R: [0, 0, 5], shoulder_L: [0, 0, -5] }, energy: .6 },
  excited: { face: { ...b('eyeWide', .7), ...b('browOuterUp', .7), browInnerUp: .45, ...b('mouthSmile', .75), ...b('cheekSquint', .3), jawOpen: .07 }, body: { spine: [2, 0, 0], chest: [-5, 0, 0], head: [-3, 0, 2], shoulder_R: [0, 0, -3], shoulder_L: [0, 0, 3] }, energy: 1.6 },
  angry: { face: { ...b('browDown', .95), ...b('eyeSquint', .4), ...b('noseSneer', .5), ...b('mouthPress', .4), ...b('mouthFrown', .35), jawForward: .3 }, body: { spine: [3, 0, 0], chest: [2, 0, 0], neck: [5, 0, 0], head: [4, 0, 0], shoulder_R: [0, 0, -5], shoulder_L: [0, 0, 5] }, energy: 1.25 },
  confused: { face: { browDownR: .6, browOuterUpL: .85, browInnerUp: .3, eyeSquintR: .35, mouthLeft: .3, mouthPucker: .18, mouthFrownL: .25 }, body: { neck: [0, 0, 5], head: [1, 6, 11] }, energy: .9 },
  laughing: { face: { ...b('mouthSmile', .95), ...b('cheekSquint', .9), ...b('eyeSquint', .75), ...b('eyeBlink', .3), jawOpen: .3, browInnerUp: .35, ...b('browOuterUp', .3) }, body: { spine: [3, 0, 0], chest: [-4, 0, 0], head: [-6, 0, 5] }, energy: 1.7 },
};

export type Hand = 'relaxed' | 'open' | 'flat' | 'fist' | 'point' | 'pinch' | 'three' | 'grip';
/** Curl in degrees per finger: thumb, index, middle, ring, little. */
export const HANDS: Record<Hand, [number, number, number, number, number]> = {
  relaxed: [8, 14, 18, 22, 26], open: [-6, 2, 4, 6, 8], flat: [4, 2, 2, 2, 3], fist: [38, 78, 82, 82, 80],
  point: [34, 2, 76, 80, 80], pinch: [24, 42, 48, 30, 24], three: [36, 0, 0, 0, 74], grip: [16, 34, 38, 40, 42],
};
export interface ArmUse { arm: string; hand: Hand }
export interface GestureClip {
  R?: ArmUse; L?: ArmUse;
  /** Seconds: anticipation to stroke, hold after stroke, return to rest. */
  stroke: number; hold: number; ret: number;
  /** Small repeated movement during the hold: joint, axis amplitude (deg), frequency. */
  osc?: { joints: Record<string, V3>; hz: number };
  body?: Record<string, V3>;
}
const R = (arm: string, hand: Hand): ArmUse => ({ arm, hand });
export const GESTURE: Record<Gesture, GestureClip> = {
  wave: { R: R('wave', 'open'), stroke: .5, hold: 1.1, ret: .55, osc: { joints: { forearm_R: [0, 0, 16], wrist_R: [0, 0, 10] }, hz: 2.4 }, body: { head: [0, 0, 5] } },
  openPalms: { R: R('open', 'open'), L: R('open', 'open'), stroke: .45, hold: .55, ret: .6, body: { chest: [-2, 0, 0] } },
  handOnHip: { R: R('hip', 'grip'), stroke: .5, hold: 2.2, ret: .6, body: { pelvis: [0, 0, 2], head: [0, 0, -5] } },
  offerRight: { R: R('open', 'open'), stroke: .4, hold: .5, ret: .55, body: { chest: [0, -4, 0] } },
  offerLeft: { L: R('open', 'open'), stroke: .4, hold: .5, ret: .55, body: { chest: [0, 4, 0] } },
  handOnHeart: { R: R('heart', 'flat'), stroke: .5, hold: 1.0, ret: .65, body: { head: [4, 0, 4] } },
  shrug: { R: R('shrug', 'open'), L: R('shrug', 'open'), stroke: .4, hold: .6, ret: .5, body: { shoulder_R: [0, 0, -13], shoulder_L: [0, 0, 13], head: [0, 0, 9] } },
  countThree: { R: R('pointUp', 'three'), stroke: .4, hold: .9, ret: .5 },
  beatBoth: { R: R('beat', 'open'), L: R('beat', 'open'), stroke: .3, hold: .7, ret: .5, osc: { joints: { forearm_R: [9, 0, 0], forearm_L: [9, 0, 0] }, hz: 1.7 } },
  beatRight: { R: R('beat', 'open'), stroke: .28, hold: .45, ret: .45, osc: { joints: { forearm_R: [10, 0, 0] }, hz: 1.8 } },
  pointViewer: { R: R('pointViewer', 'point'), stroke: .38, hold: .5, ret: .55, body: { chest: [2, 6, 0] } },
  raiseFinger: { R: R('pointUp', 'point'), stroke: .4, hold: .7, ret: .5, body: { head: [-3, 0, 3] } },
  coverMouth: { R: R('mouth', 'relaxed'), stroke: .4, hold: .9, ret: .5, osc: { joints: { chest: [2.5, 0, 0], head: [2, 0, 0] }, hz: 4.2 }, body: { spine: [4, 0, 0], head: [5, 0, 4] } },
  celebrate: { R: R('high', 'fist'), L: R('high', 'fist'), stroke: .38, hold: 1.0, ret: .6, osc: { joints: { upperarm_R: [7, 0, 0], upperarm_L: [7, 0, 0] }, hz: 2.6 }, body: { chest: [-6, 0, 0], head: [-6, 0, 0] } },
  fists: { R: R('fist', 'fist'), L: R('fist', 'fist'), stroke: .3, hold: .6, ret: .55, osc: { joints: { forearm_R: [4, 0, 0], forearm_L: [4, 0, 0] }, hz: 3.2 }, body: { spine: [3, 0, 0] } },
  chop: { R: R('chop', 'flat'), stroke: .3, hold: .5, ret: .5, osc: { joints: { forearm_R: [12, 0, 0] }, hz: 1.6 }, body: { head: [3, 0, 0] } },
  explain: { R: R('pinch', 'pinch'), L: R('open', 'open'), stroke: .45, hold: .8, ret: .6, osc: { joints: { forearm_R: [5, 4, 0] }, hz: 1.1 } },
  pointUp: { R: R('high', 'point'), stroke: .45, hold: .6, ret: .6, body: { head: [-7, 0, 0] } },
  pointRight: { L: R('pointSide', 'point'), stroke: .4, hold: .7, ret: .55, body: { chest: [0, 6, 0], head: [0, 10, 0] } },
  disagree: { R: R('stop', 'open'), stroke: .35, hold: .8, ret: .5, osc: { joints: { head: [0, 11, 0], forearm_R: [0, 0, 6] }, hz: 1.7 } },
  agree: { stroke: .2, hold: .9, ret: .3, osc: { joints: { head: [9, 0, 0], neck: [3, 0, 0] }, hz: 1.7 } },
  bigSize: { R: R('wide', 'open'), L: R('wide', 'open'), stroke: .45, hold: .7, ret: .6, body: { chest: [-4, 0, 0] } },
  weigh: { R: R('open', 'open'), L: R('open', 'open'), stroke: .4, hold: 1.1, ret: .55, osc: { joints: { forearm_R: [10, 0, 0], forearm_L: [-10, 0, 0], chest: [0, 0, 2] }, hz: .9 } },
  stopPalm: { R: R('stop', 'open'), stroke: .35, hold: .7, ret: .55 },
  pinch: { R: R('pinch', 'pinch'), stroke: .4, hold: .8, ret: .5, body: { head: [4, 0, 5] } },
  chinTouch: { R: R('chin', 'fist'), stroke: .5, hold: 1.8, ret: .6, body: { head: [3, 0, 6] } },
  bow: { R: R('heart', 'flat'), stroke: .5, hold: .4, ret: .6, body: { spine: [14, 0, 0], chest: [8, 0, 0], neck: [6, 0, 0] } },
  stretch: { R: R('stretch', 'relaxed'), L: R('stretch', 'relaxed'), stroke: .8, hold: .7, ret: .8, body: { chest: [-9, 0, 0], head: [-8, 0, 6] } },
  cupEar: { R: R('ear', 'flat'), stroke: .4, hold: 1.0, ret: .5, body: { chest: [4, 8, 0], head: [2, 10, 8] } },
  crossArms: { R: R('cross', 'grip'), L: R('cross', 'grip'), stroke: .6, hold: 2.5, ret: .7 },
};
export const HEAD_ONLY: Gesture[] = ['agree'];
