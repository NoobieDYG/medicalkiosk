export const ROLE_DOCTOR = 'doctor';
export const ROLE_HOSPITAL_ADMIN = 'hospital_admin';
export const ROLE_RECEPTIONIST = 'receptionist';
export const ROLE_SECURITY_AUDITOR = 'security_auditor';

const ROLE_LABELS = {
  [ROLE_DOCTOR]: 'Doctor',
  [ROLE_HOSPITAL_ADMIN]: 'Hospital admin',
  [ROLE_RECEPTIONIST]: 'Receptionist',
  [ROLE_SECURITY_AUDITOR]: 'Security auditor',
};

export function normalizeRole(role) {
  return role || ROLE_DOCTOR;
}

export function roleLabel(role) {
  return ROLE_LABELS[normalizeRole(role)] || 'Staff';
}

export function canEditSlip(role) {
  const value = normalizeRole(role);
  return value === ROLE_DOCTOR || value === ROLE_HOSPITAL_ADMIN;
}

export function isHospitalWide(role) {
  return normalizeRole(role) !== ROLE_DOCTOR;
}

export function queueTitle(role) {
  return isHospitalWide(role) ? 'Hospital queue' : 'My queue';
}
