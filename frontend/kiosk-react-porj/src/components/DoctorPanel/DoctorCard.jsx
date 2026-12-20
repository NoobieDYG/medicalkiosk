import './DoctorPanel.css';

// Only `id` and `name` are guaranteed by the v1 structured_data contract;
// specialty / available / next_slot are optional and degrade gracefully.
export default function DoctorCard({ doctor, index, onSelect }) {
  const { id, name, specialty, available, next_slot } = doctor;
  const displayName = name || 'Doctor';
  const availabilityKnown = typeof available === 'boolean';
  const badgeText = !availabilityKnown
    ? null
    : available
      ? next_slot
        ? `Available · ${next_slot}`
        : 'Available'
      : 'Unavailable';

  return (
    <button
      type="button"
      className="doctor-card"
      onClick={() => onSelect(id)}
      aria-label={`Select doctor ${index}: ${displayName}${specialty ? `, ${specialty}` : ''}${badgeText ? `, ${badgeText}` : ''}`}
    >
      <div className="doctor-card__index">{index}</div>

      <div className="doctor-card__info">
        <h3 className="doctor-card__name">{displayName}</h3>
        {specialty && <p className="doctor-card__specialty">{specialty}</p>}
      </div>

      {badgeText && (
        <div className={`doctor-card__badge ${available ? 'doctor-card__badge--available' : 'doctor-card__badge--unavailable'}`}>
          {badgeText}
        </div>
      )}
    </button>
  );
}
