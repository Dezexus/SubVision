import React, { useId, useState } from 'react';
import { cn } from '../lib';

interface SliderProps extends Omit<React.InputHTMLAttributes<HTMLInputElement>, 'onChange'> {
  label?: string;
  valueDisplay?: string | number;
  suffix?: string;
  onChange?: (e: React.ChangeEvent<HTMLInputElement>) => void;
}

/**
 * Custom slider component for numeric value adjustments.
 */
export const Slider = ({ label, valueDisplay, suffix, className, onChange, ...props }: SliderProps) => {
  const { min: rawMin, max: rawMax, step, name, value, ...restProps } = props;
  const min = Number(rawMin) || 0;
  const max = Number(rawMax) || 100;

  const id = useId();
  const [localValue, setLocalValue] = useState<number>(Number(value) || 0);
  const [prevValue, setPrevValue] = useState(value);

  if (value !== prevValue) {
    setPrevValue(value);
    setLocalValue(Number(value) || 0);
  }

  const percentage = Math.min(Math.max(((localValue - min) / (max - min)) * 100, 0), 100);
  const isEditable = valueDisplay === undefined;

  const handleRangeChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setLocalValue(Number(e.target.value));
    if (onChange) onChange(e);
  };

  const handleInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setLocalValue(Number(e.target.value));
  };

  const handleInputCommit = () => {
    if (onChange && localValue !== Number(value)) {
      onChange({
        target: { value: String(localValue), name: name }
      } as React.ChangeEvent<HTMLInputElement>);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') {
      handleInputCommit();
    }
  };

  return (
    <div className={cn("w-full space-y-2 group/slider", className)}>
      <div className="flex justify-between items-center">
        {label ? (
          <label htmlFor={id} className="text-sm font-semibold select-none">
            {label}
          </label>
        ) : <span />}

        {isEditable ? (
            <div className="flex items-center text-[13px] font-mono text-txt-muted">
              <input
                  type="number"
                  aria-label={label}
                  disabled={props.disabled}
                  value={localValue}
                  onChange={handleInputChange}
                  onBlur={handleInputCommit}
                  onKeyDown={handleKeyDown}
                  className="w-14 bg-transparent text-right focus:text-txt-main focus:bg-bg-hover rounded px-1 transition-colors outline-none appearance-none [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                  min={min}
                  max={max}
                  step={step}
              />
              {suffix && (
                  <span className="ml-0.5 select-none">
                      {suffix}
                  </span>
              )}
            </div>
        ) : (
            valueDisplay && (
                <div className="text-[13px] font-mono text-txt-muted">
                    {valueDisplay}
                </div>
            )
        )}
      </div>

      <div className="relative h-4 flex items-center group/track cursor-pointer">
        <input
          id={id}
          type="range"
          className="peer w-full absolute z-20 opacity-0 cursor-pointer h-full m-0 disabled:cursor-not-allowed"
          value={localValue}
          onChange={handleRangeChange}
          min={min}
          max={max}
          step={step}
          name={name}
          {...restProps}
        />

        <div className="w-full h-1.5 bg-border-strong rounded-full overflow-hidden relative z-10 pointer-events-none peer-disabled:opacity-45 peer-focus-visible:outline-2 peer-focus-visible:outline-offset-4 peer-focus-visible:outline-brand-400">
          <div
            className="h-full bg-brand-500 transition-all duration-75 ease-out"
            style={{ width: `${percentage}%` }}
          />
        </div>

        <div
          className="absolute h-4 w-4 bg-brand-500 rounded-full z-10 pointer-events-none"
          style={{ left: `calc(${percentage}% - ${(percentage / 100) * 16}px)` }}
        />
      </div>
    </div>
  );
};