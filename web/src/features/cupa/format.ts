const NARROW_SPACE = '\u202f';

/** `1234567.5` → `1 234 567,5`. Works on the string, so no digit is ever lost to a float. */
export function formatNumber(value: string): string {
  const [whole = '', decimals] = value.split('.');
  const grouped =
    whole.length > 4 ? whole.replace(/\B(?=(\d{3})+$)/g, NARROW_SPACE) : whole;
  return decimals ? `${grouped},${decimals}` : grouped;
}

const ESTIMATE = /^\d{1,12}(?:[.,]\d{1,6})?$/;

export const isEstimate = (text: string) => ESTIMATE.test(text.trim());

/** `1.000` is one, not a thousand: worth a warning, since the comma and the dot are decimal here. */
export function looksLikeThousands(text: string): boolean {
  return /^[1-9]\d{0,2}[.,]\d{3}$/.test(text.trim());
}

/** The canonical form the server will store: dot separator, no superfluous zeros. */
export function normalizeEstimate(text: string): string {
  const [whole = '', decimals = ''] = text.trim().replace(',', '.').split('.');
  const kept = decimals.replace(/0+$/, '');
  return (whole.replace(/^0+(?=\d)/, '') || '0') + (kept ? `.${kept}` : '');
}

export const twoDigits = (value: number) => String(value).padStart(2, '0');

/** `19 intrebari`, `26 de intrebari`. */
export const questionsText = (count: number) =>
  `${count} ${count % 100 === 0 || count % 100 >= 20 ? 'de ' : ''}${count === 1 ? 'intrebare' : 'intrebari'}`;

/** `1 punct`, `3 puncte`. */
export const pointsText = (points: number) => `${points} ${points === 1 ? 'punct' : 'puncte'}`;
