import Field from '../components/Field'
import Icon from '../components/Icon'
import { rupees } from '../format'

const AMOUNTS = ['200', '300', '500', '1000']

interface Props {
  /** Null means "no limit". */
  budget: string | null
  error?: string
  onChange: (budget: string | null) => void
}

export default function BudgetChoice({ budget, error, onChange }: Props) {
  return (
    <fieldset className="card">
      <legend>
        Budget per order <span className="optional">Optional</span>
      </legend>
      <p className="hint">Genie refuses to place an order that costs more than this.</p>
      <div className="chips">
        {[...AMOUNTS, null].map((amount) => {
          const isChosen =
            amount === null ? budget === null : Boolean(budget) && Number(budget) === Number(amount)
          return (
            <label key={amount} className="option chip">
              <input
                type="radio"
                name="limit"
                checked={isChosen}
                onChange={() => onChange(amount)}
              />
              {isChosen && <Icon name="check" />}
              {amount === null ? 'No limit' : rupees(amount)}
            </label>
          )
        })}
      </div>
      <Field
        label="Custom amount in rupees"
        name="budget"
        unit="₹"
        inputMode="decimal"
        autoComplete="off"
        placeholder={budget === null ? 'No limit' : undefined}
        value={budget ?? ''}
        error={error}
        onChange={(event) => onChange(event.target.value)}
      />
    </fieldset>
  )
}
