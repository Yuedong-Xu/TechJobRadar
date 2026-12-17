// How numbers and times read on every page.

const numberFormat = new Intl.NumberFormat('en-CA')

/** 42537 -> "42,537". */
export function formatCount(count) {
  return numberFormat.format(count)
}

/** A time from the API (ISO 8601) -> "Dec 5, 2026, 9:04 p.m." in the viewer's time zone. */
export function formatTime(iso) {
  if (!iso) return 'never'
  return new Date(iso).toLocaleString('en-CA', { dateStyle: 'medium', timeStyle: 'short' })
}

/** A time from the API -> "today", "yesterday", "3 days ago" or a date, for "first seen". */
export function formatDaysAgo(iso, now = new Date()) {
  const days = Math.floor((now - new Date(iso)) / 86_400_000)
  if (days <= 0) return 'today'
  if (days === 1) return 'yesterday'
  if (days < 30) return `${days} days ago`
  return new Date(iso).toLocaleDateString('en-CA', { dateStyle: 'medium' })
}
