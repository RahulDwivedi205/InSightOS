export const TIMEZONES = ["Asia/Kolkata", "UTC", "America/New_York", "Europe/London", "Asia/Singapore"];
export const CURRENCIES = ["INR", "USD", "EUR", "GBP", "SGD"];

/** Keeps a saved value selectable even when it isn't one of the usual choices. */
export const withCurrent = (options: string[], current: string) =>
  !current || options.includes(current) ? options : [current, ...options];
