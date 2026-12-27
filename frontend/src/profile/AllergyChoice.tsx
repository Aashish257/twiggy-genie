import type { Allergen } from '../api/types'
import Icon from '../components/Icon'
import { ALLERGENS } from '../format'

const names = new Intl.ListFormat('en-IN', { type: 'conjunction' })

interface Props {
  /** An empty list means "no allergies", and null means "not answered". */
  allergens: Allergen[] | null
  error?: string
  onChange: (allergens: Allergen[] | null) => void
}

export default function AllergyChoice({ allergens, error, onChange }: Props) {
  function toggle(allergen: Allergen) {
    const chosen = allergens ?? []
    const next = chosen.includes(allergen)
      ? chosen.filter((item) => item !== allergen)
      : [...chosen, allergen]
    // Removing the last one does not mean "no allergies". The user has to say that.
    onChange(next.length ? next : null)
  }

  let summary = 'Not answered yet. Choose your allergies, or “No allergies”.'
  if (allergens?.length === 0) summary = 'You told Genie that you have no allergies.'
  else if (allergens) {
    const chosen = (Object.keys(ALLERGENS) as Allergen[]).filter((item) => allergens.includes(item))
    summary = `Genie leaves out dishes recorded with ${names.format(
      chosen.map((item) => ALLERGENS[item].toLowerCase()),
    )}.`
  }

  return (
    <fieldset className="card">
      <legend>Food allergies</legend>
      <div className="chips">
        {(Object.keys(ALLERGENS) as Allergen[]).map((value) => (
          <Chip
            key={value}
            label={ALLERGENS[value]}
            isChosen={allergens?.includes(value) ?? false}
            onToggle={() => toggle(value)}
          />
        ))}
      </div>
      <div className="chips chips-none">
        <Chip
          label="No allergies"
          isChosen={allergens?.length === 0}
          onToggle={() => onChange(allergens?.length === 0 ? null : [])}
        />
      </div>
      <p role="status" className={allergens ? undefined : 'unanswered'}>
        {summary}
      </p>
      {error && <p className="field-error">{error}</p>}
      <div className="notice">
        <Icon name="alert" />
        <div className="notice-text allergy-limits">
          <p>
            <strong>Genie can check only these seven.</strong> The menus record no other allergens,
            and nobody can verify cross-contamination in a kitchen.
          </p>
          <p>
            If you have another allergy, tell Genie in every new chat. It then offers no food in
            that chat. This is not saved in your profile, so it does not protect you in other chats
            or in other apps that you connect to Twiggy Genie.
          </p>
        </div>
      </div>
    </fieldset>
  )
}

interface ChipProps {
  label: string
  isChosen: boolean
  onToggle: () => void
}

function Chip({ label, isChosen, onToggle }: ChipProps) {
  return (
    <label className="option chip">
      <input type="checkbox" name="allergens" checked={isChosen} onChange={onToggle} />
      <Icon name={isChosen ? 'check' : 'plus'} />
      {label}
    </label>
  )
}
