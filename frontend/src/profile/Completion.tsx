import type { Profile } from '../api/types'
import Icon from '../components/Icon'
import { focusControl, isAnswered, REQUIREMENTS } from './draft'
import type { Draft } from './draft'

interface Props {
  profile: Profile
  draft: Draft
}

/** How much of what Genie needs is saved, and what is missing. */
export default function Completion({ profile, draft }: Props) {
  const missing = REQUIREMENTS.filter(({ fields }) =>
    fields.some((field) => profile.missing_fields.includes(field)),
  )
  const saved = REQUIREMENTS.length - missing.length
  /** Saved, but no longer in the form. */
  const lost = REQUIREMENTS.filter(
    (requirement) => !missing.includes(requirement) && !isAnswered(requirement, draft),
  )
  const isComplete = profile.missing_fields.length === 0

  return (
    <section className="card completion" aria-labelledby="completion">
      <div className="completion-head">
        <h2 id="completion">
          {isComplete ? (
            <>
              <Icon name="check" /> Your profile is complete
            </>
          ) : (
            'Complete your profile'
          )}
        </h2>
        <p className="hint">
          {saved} of {REQUIREMENTS.length} required details saved
        </p>
      </div>
      <div className="completion-bar" aria-hidden="true">
        <span style={{ width: `${(saved / REQUIREMENTS.length) * 100}%` }} />
      </div>
      {!isComplete && (
        <div className="completion-missing">
          <p id="missing">Genie still needs:</p>
          <ul aria-labelledby="missing">
            {missing.map((requirement) => (
              <li key={requirement.label}>
                {isAnswered(requirement, draft) ? (
                  <span className="missing missing-ready">
                    <Icon name="check" /> {requirement.label}: save to finish
                  </span>
                ) : (
                  <button
                    type="button"
                    className="missing"
                    onClick={() => focusControl(requirement.control)}
                  >
                    {requirement.label}
                  </button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      {lost.length > 0 && (
        <p>
          You removed: {lost.map(({ label }) => label.toLowerCase()).join(', ')}. If you save now,
          Genie cannot find food for you until you fill it in again.
        </p>
      )}
    </section>
  )
}
