import type { InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from "react";

interface FieldProps {
  id: string;
  label: string;
  hideLabel?: boolean;
  className?: string;
}

function Labelled({ id, label, hideLabel, className, children }: FieldProps & { children: ReactNode }) {
  return (
    <div className={className}>
      <label htmlFor={id} className={hideLabel ? "sr-only" : "label"}>
        {label}
      </label>
      {children}
    </div>
  );
}

export function TextField({
  id,
  label,
  hideLabel,
  className,
  inputClassName = "",
  ...rest
}: FieldProps & { inputClassName?: string } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <Labelled {...{ id, label, hideLabel, className }}>
      <input id={id} type="text" {...rest} className={`input ${inputClassName}`} />
    </Labelled>
  );
}

export type Option = string | { value: string; label: string };

export function SelectField({
  id,
  label,
  hideLabel,
  className,
  options,
  ...rest
}: FieldProps & { options: readonly Option[] } & SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <Labelled {...{ id, label, hideLabel, className }}>
      <select id={id} {...rest} className="input">
        {options.map((o) => {
          const { value, label: text } = typeof o === "string" ? { value: o, label: o } : o;
          return (
            <option key={value} value={value}>
              {text}
            </option>
          );
        })}
      </select>
    </Labelled>
  );
}
