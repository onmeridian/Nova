export function buildPreviewQuery(purpose, files) {
  // File names must never count toward the required mission.
  const mission = purpose.trim();
  if (!mission) return { error: 'Agent Instructions & Mission is required.' };
  if (Array.from(mission).length < 3) {
    return { error: 'Agent Instructions & Mission must contain at least 3 characters.' };
  }

  const names = files.map(file => file.name).join(', ');
  const query = names ? mission + '\n[Attached Knowledge Files: ' + names + ']' : mission;
  if (Array.from(query).length > 10000) {
    return { error: 'Shorten the instructions or file names to fit the 10,000 character limit.' };
  }
  return { query };
}
