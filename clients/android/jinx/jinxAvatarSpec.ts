/**
 * Strict reference-based specification, bone map, and animation/expression
 * presets for the Jinx 3D avatar in React Native (100% offline/air-gapped).
 *
 * NOTE: Color hex values are HSV-masked median samples from uploaded master sheets.
 * Body & facial dimensions are proportionally estimated from 2D reference sheets
 * anchored to 162.0 cm / 7.5H (H = 21.6 cm) — NOT physically verified scans.
 */

export type AvatarState =
  | 'IDLE'
  | 'WALKING'
  | 'LISTENING'
  | 'THINKING'
  | 'SPEAKING'
  | 'EXCITED'
  | 'ANGRY'
  | 'LAUGHING'
  | 'SLEEPING';

export type CameraPreset =
  | 'full'
  | 'threeQuarter'
  | 'face'
  | 'profile'
  | 'back';

export type ExpressionId =
  | 'neutral'
  | 'bored_01'
  | 'annoyed_blush_02'
  | 'exhausted_03'
  | 'glare_04'
  | 'tsundere_05'
  | 'spaced_out_06'
  | 'stoic_tired'
  | 'grime_fury'
  | 'manic_grin'
  | 'scream_rage'
  | 'sly_smirk'
  | 'sad_downturned';

/**
 * HSV-masked dominant median colors sampled from uploaded master sheets.
 * Status: VERIFIED_FROM_REFERENCE_PIXELS
 */
export const JINX_VERIFIED_PALETTE = {
  hairHighlight: '#1890C2', // 2.jpg
  hairMidtone: '#235272', // 5.jpg
  hairDeepShadow: '#08204E', // 2.jpg
  pantsPlumBase: '#492B3F', // 5.jpg
  pantsDarkStripe: '#2B1422', // 5.jpg
  bootLacesMagenta: '#502A3E', // 5.jpg
  irisManicPink: '#914560', // 3.jpg
  irisDefaultBlue: '#1890C2', // neutral blue eyes
  skinFairCool: '#BBA59A', // 5.jpg
  strapOliveBrass: '#6C614E', // 5.jpg
} as const;

/**
 * Proportionally estimated modeling dimensions (cm / mm).
 * Status: ESTIMATED_FROM_2D_MASTER_SHEETS (total height anchored at 162.0 cm / 7.5H)
 */
export const JINX_ESTIMATED_DIMENSIONS = {
  measurementStatus: 'ESTIMATED_FROM_2D_MASTER_SHEETS' as const,
  totalHeightCm: 162.0,
  headUnits: 7.5,
  headHeightCm: 21.6, // 1H
  headWidthCm: 14.7, // 0.68H
  neckLengthCm: 7.3, // 0.34H
  shoulderWidthCm: 32.8, // 1.52H
  bustCm: 78.0,
  waistCm: 58.0,
  hipCm: 84.0,
  torsoLengthCm: 46.4,
  upperArmCm: 27.0,
  forearmCm: 24.2,
  handLengthCm: 16.8,
  inseamCm: 81.0,
  thighCm: 40.0,
  shinCm: 35.6,
  bootHeightCm: 19.8,
  braidLengthCm: 138.0, // ~6.40H
  faceMm: {
    thirds: [62, 63, 58] as const, // forehead : midface : lower
    eyeWidth: 35,
    eyeHeightNeutral: 26,
    eyeHeightManic: 33,
    intercanthalSpacing: 35, // 1:1 ratio
    irisDiameter: 17.5,
    noseLength: 62,
    alarWidth: 29,
    mouthWidth: 50,
    smirkCornerLiftRight: 8,
    bangSweepDrop: 227,
    earHeight: 60,
    jawAngleDegRange: [62, 66] as const,
  },
} as const;

/**
 * Exact node hierarchy names matching `assets/jinx_avatar_rigged.glb` (74 nodes).
 */
export const JINX_GLB_NODES = {
  root: 'root',
  pelvis: 'pelvis',
  spine: 'spine',
  chest: 'chest',
  neck: 'neck',
  head: 'head',
  jaw: 'jaw',
  lips: 'lips',
  nose: 'nose',
  eyeL: 'eye_L',
  eyeR: 'eye_R',
  irisL: 'iris_L',
  irisR: 'iris_R',
  browL: 'brow_L',
  browR: 'brow_R',
  shoulderL: 'shoulder_L',
  upperarmL: 'upperarm_L',
  forearmL: 'forearm_L',
  wristL: 'wrist_L',
  shoulderR: 'shoulder_R',
  upperarmR: 'upperarm_R',
  forearmR: 'forearm_R',
  wristR: 'wrist_R',
  hipL: 'hip_L',
  thighL: 'thigh_L',
  shinL: 'shin_L',
  ankleL: 'ankle_L',
  hipR: 'hip_R',
  thighR: 'thigh_R',
  shinR: 'shin_R',
  ankleR: 'ankle_R',
  braidL: [
    'braid_L_01',
    'braid_L_02',
    'braid_L_03',
    'braid_L_04',
    'braid_L_05',
    'braid_L_06',
  ] as const,
  braidR: [
    'braid_R_01',
    'braid_R_02',
    'braid_R_03',
    'braid_R_04',
    'braid_R_05',
    'braid_R_06',
  ] as const,
} as const;

export interface ExpressionRigWeights {
  /** Fallback bone-level controls for `jinx_avatar_rigged.glb` */
  browAngleL: number; // radians
  browAngleR: number; // radians
  browHeightOffset: number; // meters
  jawOpen: number; // 0..1
  eyeOpen: number; // 0..1.35
  irisColor: string;
  /** Standard ARKit-52 morph target weights for sculpted high-poly GLB/VRM clones */
  arkitMorphs: Partial<Record<string, number>>;
}

export const JINX_EXPRESSIONS: Record<ExpressionId, ExpressionRigWeights> = {
  neutral: {
    browAngleL: 0.0,
    browAngleR: 0.0,
    browHeightOffset: 0.0,
    jawOpen: 0.0,
    eyeOpen: 1.0,
    irisColor: JINX_VERIFIED_PALETTE.irisDefaultBlue,
    arkitMorphs: {},
  },
  bored_01: {
    browAngleL: 0.05,
    browAngleR: -0.04,
    browHeightOffset: -0.002,
    jawOpen: 0.0,
    eyeOpen: 0.65,
    irisColor: JINX_VERIFIED_PALETTE.irisDefaultBlue,
    arkitMorphs: { eyeBlinkLeft: 0.35, eyeBlinkRight: 0.35, mouthFrownLeft: 0.25, mouthFrownRight: 0.2 },
  },
  annoyed_blush_02: {
    browAngleL: -0.22,
    browAngleR: 0.22,
    browHeightOffset: -0.005,
    jawOpen: 0.0,
    eyeOpen: 0.85,
    irisColor: JINX_VERIFIED_PALETTE.irisDefaultBlue,
    arkitMorphs: { browDownLeft: 0.7, browDownRight: 0.7, mouthPucker: 0.35, cheekSquintLeft: 0.2, cheekSquintRight: 0.2 },
  },
  exhausted_03: {
    browAngleL: 0.14,
    browAngleR: -0.14,
    browHeightOffset: 0.003,
    jawOpen: 0.12,
    eyeOpen: 0.52,
    irisColor: JINX_VERIFIED_PALETTE.irisDefaultBlue,
    arkitMorphs: { eyeBlinkLeft: 0.48, eyeBlinkRight: 0.48, browInnerUp: 0.55, jawOpen: 0.12 },
  },
  glare_04: {
    browAngleL: -0.28,
    browAngleR: 0.28,
    browHeightOffset: -0.007,
    jawOpen: 0.0,
    eyeOpen: 0.78,
    irisColor: JINX_VERIFIED_PALETTE.irisDefaultBlue,
    arkitMorphs: { browDownLeft: 0.9, browDownRight: 0.9, mouthFrownLeft: 0.4, mouthFrownRight: 0.4 },
  },
  tsundere_05: {
    browAngleL: -0.2,
    browAngleR: 0.18,
    browHeightOffset: -0.004,
    jawOpen: 0.0,
    eyeOpen: 0.88,
    irisColor: JINX_VERIFIED_PALETTE.irisDefaultBlue,
    arkitMorphs: { browDownLeft: 0.65, browDownRight: 0.6, mouthLeft: 0.25, mouthFrownRight: 0.3 },
  },
  spaced_out_06: {
    browAngleL: 0.1,
    browAngleR: -0.1,
    browHeightOffset: 0.002,
    jawOpen: 0.28,
    eyeOpen: 0.48,
    irisColor: JINX_VERIFIED_PALETTE.irisDefaultBlue,
    arkitMorphs: { eyeBlinkLeft: 0.52, eyeBlinkRight: 0.52, jawOpen: 0.28 },
  },
  stoic_tired: {
    browAngleL: 0.04,
    browAngleR: -0.04,
    browHeightOffset: -0.001,
    jawOpen: 0.0,
    eyeOpen: 0.7,
    irisColor: JINX_VERIFIED_PALETTE.irisDefaultBlue,
    arkitMorphs: { eyeBlinkLeft: 0.3, eyeBlinkRight: 0.3 },
  },
  grime_fury: {
    browAngleL: -0.32,
    browAngleR: 0.32,
    browHeightOffset: -0.008,
    jawOpen: 0.06,
    eyeOpen: 0.75,
    irisColor: JINX_VERIFIED_PALETTE.irisDefaultBlue,
    arkitMorphs: { browDownLeft: 1.0, browDownRight: 1.0, noseSneerLeft: 0.5, noseSneerRight: 0.5, mouthPressLeft: 0.4, mouthPressRight: 0.4 },
  },
  manic_grin: {
    browAngleL: 0.16,
    browAngleR: -0.16,
    browHeightOffset: 0.008,
    jawOpen: 0.35,
    eyeOpen: 1.28,
    irisColor: JINX_VERIFIED_PALETTE.irisManicPink,
    arkitMorphs: { eyeWideLeft: 0.9, eyeWideRight: 0.9, mouthSmileLeft: 1.0, mouthSmileRight: 1.0, jawOpen: 0.35 },
  },
  scream_rage: {
    browAngleL: -0.3,
    browAngleR: 0.3,
    browHeightOffset: -0.005,
    jawOpen: 0.92,
    eyeOpen: 1.22,
    irisColor: JINX_VERIFIED_PALETTE.irisDefaultBlue,
    arkitMorphs: { browDownLeft: 0.95, browDownRight: 0.95, eyeWideLeft: 0.75, eyeWideRight: 0.75, jawOpen: 0.92, mouthFunnel: 0.35 },
  },
  sly_smirk: {
    browAngleL: 0.08,
    browAngleR: -0.16,
    browHeightOffset: 0.002,
    jawOpen: 0.0,
    eyeOpen: 0.85,
    irisColor: JINX_VERIFIED_PALETTE.irisDefaultBlue,
    arkitMorphs: { mouthSmileRight: 0.75, mouthSmileLeft: 0.1, browOuterUpLeft: 0.35 },
  },
  sad_downturned: {
    browAngleL: 0.24,
    browAngleR: -0.24,
    browHeightOffset: 0.004,
    jawOpen: 0.05,
    eyeOpen: 0.58,
    irisColor: JINX_VERIFIED_PALETTE.irisDefaultBlue,
    arkitMorphs: { browInnerUp: 0.95, mouthFrownLeft: 0.7, mouthFrownRight: 0.7, eyeBlinkLeft: 0.4, eyeBlinkRight: 0.4 },
  },
};

export const CAMERA_PRESETS: Record<
  CameraPreset,
  { position: [number, number, number]; target: [number, number, number] }
> = {
  full: { position: [0, 0.95, 2.85], target: [0, 0.82, 0] },
  threeQuarter: { position: [1.55, 1.05, 2.2], target: [0, 0.85, 0] },
  face: { position: [0, 1.48, 0.72], target: [0, 1.45, 0] },
  profile: { position: [2.45, 0.95, 0], target: [0, 0.82, 0] },
  back: { position: [0, 0.95, -2.85], target: [0, 0.82, 0] },
};

export const STATE_DEFAULT_EXPRESSION: Record<AvatarState, ExpressionId> = {
  IDLE: 'sly_smirk',
  WALKING: 'bored_01',
  LISTENING: 'neutral',
  THINKING: 'bored_01',
  SPEAKING: 'sly_smirk',
  EXCITED: 'manic_grin',
  ANGRY: 'grime_fury',
  LAUGHING: 'manic_grin',
  SLEEPING: 'spaced_out_06',
};

// ---- the shared event contract (schemas/avatar_event.py is the source of truth) ----
export type PersonaId = 'architect' | 'skeptic' | 'lateral' | 'deadpool';

/** The six expressions the event stream speaks. The rig keeps its own preset names. */
export type EventExpression = 'sly_smirk' | 'bored' | 'angry_soot' | 'manic_pink' | 'scream_rage' | 'sad_downturned';

export interface AvatarEvent {
  state: AvatarState;
  expression: EventExpression;
  persona: PersonaId;
  intensity: number;          // 0.0 – 1.0
  audio_level: number;        // 0.0 – 1.0
  caption: string;
  watch_summary: string;      // max 140 chars, one sentence for deadpool
}

/** Event expression -> the rig preset that shows it (section: dual-driver integration). */
export const EVENT_TO_RIG: Record<EventExpression, ExpressionId> = {
  sly_smirk: 'sly_smirk',
  bored: 'bored_01',
  angry_soot: 'grime_fury',
  manic_pink: 'manic_grin',
  scream_rage: 'grime_fury',
  sad_downturned: 'spaced_out_06',
};
