// Simple named states for the top-level screen. Kept as plain constants
// rather than a full state-machine library — welcome -> conversation ->
// token -> back to welcome, plus an emergency handoff state that can be
// entered from conversation and reset back to welcome.

export const SCREEN = {
  WELCOME: 'welcome',
  CONVERSATION: 'conversation',
  EMERGENCY: 'emergency',
  TOKEN: 'token',
};

// Human-readable labels for the backend triage stage values. Unknown
// stages fall back to a readable form of the raw value.
const STAGE_LABELS = {
  greeting: 'Getting started',
  onboarding: 'Getting started',
  identity: 'Your details',
  demographics: 'Your details',
  chief_complaint: 'Symptoms',
  symptoms: 'Symptoms',
  history: 'Medical history',
  follow_up: 'Follow-up questions',
  clarification: 'Clarifying',
  department_recommendation: 'Finding a department',
  doctor_selection: 'Choosing a doctor',
  doctor_recommendation: 'Choosing a doctor',
  ready_to_finalize: 'Confirm your booking',
  finalized: 'Done',
  emergency_escalation: 'Urgent staff assistance',
};

export function stageLabel(stage) {
  if (!stage) return '';
  const key = String(stage).toLowerCase();
  if (STAGE_LABELS[key]) return STAGE_LABELS[key];
  return key
    .split('_')
    .filter(Boolean)
    .map((word) => word[0].toUpperCase() + word.slice(1))
    .join(' ');
}

// Centralizes the transition rules so AssistantShell doesn't scatter
// "which screen comes next" logic across event handlers.
export function nextScreen(current, event) {
  if (event === 'reset') return SCREEN.WELCOME;

  switch (current) {
    case SCREEN.WELCOME:
      if (event === 'start') return SCREEN.CONVERSATION;
      return current;
    case SCREEN.CONVERSATION:
      if (event === 'token_issued') return SCREEN.TOKEN;
      if (event === 'emergency_escalation') return SCREEN.EMERGENCY;
      return current;
    case SCREEN.EMERGENCY:
      if (event === 'token_issued') return SCREEN.TOKEN;
      return current;
    case SCREEN.TOKEN:
      return current;
    default:
      return current;
  }
}
