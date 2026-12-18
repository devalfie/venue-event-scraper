const state = { events: [], metadata: {} };
const $ = (id) => document.getElementById(id);

function headers() {
  const key = $('api-key').value.trim();
  return key ? { 'X-API-Key': key } : {};
}

async function getJson(path) {
  const response = await fetch(path, { headers: headers() });
  if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
  return response.json();
}

function showError(message) {
  $('error').textContent = message;
  $('error').hidden = !message;
}

function render() {
  const status = $('status').value;
  const query = $('search').value.trim().toLowerCase();
  const filtered = state.events.filter((event) => {
    if (status && event.review_status !== status) return false;
    if (query && ![event.title, event.venue, event.link, event.source_url].join(' ').toLowerCase().includes(query)) return false;
    return true;
  });
  const container = $('events');
  container.replaceChildren();
  if (!filtered.length) {
    container.innerHTML = '<p class="empty">No events match this view.</p>';
    return;
  }
  for (const event of filtered) {
    const card = document.createElement('article');
    card.className = 'event';
    const date = event.date || 'Date not supplied';
    const time = event.time ? ` · ${event.time}` : '';
    card.innerHTML = `<div><h2></h2><p class="event-meta"></p><p class="event-meta">${event.review_status || 'unreviewed'} · confidence ${Number(event.confidence_score || 0).toFixed(2)}</p>${event.link ? `<a target="_blank" rel="noreferrer"></a>` : ''}</div><div class="actions"></div>`;
    card.querySelector('h2').textContent = event.title || 'Untitled event';
    card.querySelector('.event-meta').textContent = `${event.venue || 'Unknown venue'} · ${date}${time}`;
    if (event.link) { const link = card.querySelector('a'); link.href = event.link; link.textContent = 'Open source'; }
    const actions = card.querySelector('.actions');
    if (event.review_status === 'pending') {
      const confirm = document.createElement('button'); confirm.className = 'confirm'; confirm.textContent = 'Confirm'; confirm.onclick = () => review(event.event_id, 'approve');
      const wrong = document.createElement('button'); wrong.className = 'wrong'; wrong.textContent = 'Declare wrong'; wrong.onclick = () => review(event.event_id, 'reject');
      actions.append(confirm, wrong);
    }
    container.append(card);
  }
}

async function review(eventId, action) {
  try {
    showError('');
    const response = await fetch(`/review-queue/${encodeURIComponent(eventId)}/${action}`, { method: 'POST', headers: headers() });
    if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
    await load();
  } catch (error) { showError(error.message); }
}

async function load() {
  try {
    showError('');
    const [events, metadata] = await Promise.all([getJson('/events?limit=10000'), getJson('/health')]);
    state.events = events;
    state.metadata = metadata;
    const count = (value) => state.events.filter((event) => event.review_status === value).length;
    $('pending-count').textContent = count('pending');
    $('approved-count').textContent = count('approved');
    $('rejected-count').textContent = count('rejected');
    $('run-status').textContent = `${metadata.event_count || events.length} events · last scrape ${metadata.last_scraped || 'unknown'}`;
    render();
  } catch (error) { showError(error.message); $('run-status').textContent = 'Unable to load database'; }
}

$('refresh').onclick = load;
$('search').oninput = render;
$('status').onchange = render;
$('api-key').value = sessionStorage.getItem('venue-api-key') || '';
$('api-key').onchange = () => { sessionStorage.setItem('venue-api-key', $('api-key').value.trim()); load(); };
load();
