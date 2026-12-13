const DAY = 864e5;

// The heading a chat is listed under.
export function dayOf(time: number): string {
  const start = new Date().setHours(0, 0, 0, 0);
  if (time >= start) return "Today";
  if (time >= start - DAY) return "Yesterday";
  return time >= start - 6 * DAY ? "This Week" : "Earlier";
}

export function greetingAt(hour: number): string {
  return `Good ${hour < 5 ? "night" : hour < 12 ? "morning" : hour < 18 ? "afternoon" : "evening"}, sir.`;
}
