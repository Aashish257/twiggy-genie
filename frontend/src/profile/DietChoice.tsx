import type { ComponentProps } from 'react'
import type { Diet } from '../api/types'
import Icon from '../components/Icon'
import { DIETS } from '../format'

const DETAILS: Record<Diet, { icon: ComponentProps<typeof Icon>['name']; text: string }> = {
  veg: { icon: 'leaf', text: 'No meat, fish or egg' },
  jain: { icon: 'sprout', text: 'Only dishes marked Jain-friendly' },
  eggetarian: { icon: 'egg', text: 'Vegetarian dishes and egg' },
  nonveg: { icon: 'drumstick', text: 'Everything, with meat and fish' },
}

interface Props {
  diet: Diet | null
  error?: string
  onChange: (diet: Diet) => void
}

export default function DietChoice({ diet, error, onChange }: Props) {
  return (
    <fieldset className="card">
      <legend>What do you eat?</legend>
      <div className="diets">
        {(Object.keys(DIETS) as Diet[]).map((value) => (
          <label key={value} className="option diet">
            <input
              type="radio"
              name="diet"
              aria-labelledby={`diet-${value}`}
              aria-describedby={`diet-${value}-text`}
              checked={diet === value}
              onChange={() => onChange(value)}
            />
            <span className="diet-icon">
              <Icon name={DETAILS[value].icon} />
            </span>
            <span>
              <span id={`diet-${value}`} className="diet-name">
                {DIETS[value]}
              </span>
              <span id={`diet-${value}-text`} className="hint">
                {DETAILS[value].text}
              </span>
            </span>
            {diet === value && (
              <span className="diet-check">
                <Icon name="check" />
              </span>
            )}
          </label>
        ))}
      </div>
      {error && <p className="field-error">{error}</p>}
    </fieldset>
  )
}
