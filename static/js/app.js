const csrf = document.querySelector('meta[name="csrf-token"]')?.content;
const pendingPanel = document.querySelector('#pending-action');
let pendingId = null;

async function refreshPending() {
  if (!pendingPanel) return;
  const response = await fetch('/api/conversation/pending');
  if (!response.ok) return;
  const data = await response.json();
  const action = data.pending_action;
  pendingId = action?.id ?? null;
  pendingPanel.hidden = !action;
  if (action) {
    document.querySelector('#action-description').textContent = action.description;
    document.querySelector('#action-target').textContent = JSON.stringify(action.target);
  }
}

async function resolvePending(decision) {
  if (!pendingId) return;
  const response = await fetch('/api/conversation/confirmation', {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'x-csrf-token': csrf },
    body: JSON.stringify({ action_id: pendingId, decision }),
  });
  const data = await response.json();
  document.querySelector('#action-status').textContent = response.ok
    ? (decision === 'confirm' ? 'Ação autorizada.' : 'Ação cancelada.')
    : (data.detail || 'Não foi possível resolver a ação.');
  await refreshPending();
}

document.querySelector('#confirm-action')?.addEventListener('click', () => resolvePending('confirm'));
document.querySelector('#cancel-action')?.addEventListener('click', () => resolvePending('cancel'));
document.querySelector('#voice-action')?.addEventListener('click', () => {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!pendingId || !SpeechRecognition) {
    document.querySelector('#action-status').textContent = 'Comando de voz indisponível neste navegador.';
    return;
  }
  const recognition = new SpeechRecognition();
  recognition.lang = 'pt-BR';
  recognition.interimResults = false;
  recognition.maxAlternatives = 1;
  recognition.onresult = (event) => {
    const command = event.results[0][0].transcript.trim().toLocaleLowerCase('pt-BR');
    if (command === 'confirmar' || command === 'cancelar') resolvePending(command === 'confirmar' ? 'confirm' : 'cancel');
    else document.querySelector('#action-status').textContent = 'Diga “Confirmar” ou “Cancelar”.';
  };
  recognition.start();
});
window.addEventListener('keydown', (event) => {
  if (!pendingId || event.repeat || event.target instanceof HTMLInputElement || event.target instanceof HTMLTextAreaElement) return;
  const command = event.key.trim().toLocaleLowerCase('pt-BR');
  if (command === 'confirmar' || command === 'cancelar') resolvePending(command === 'confirmar' ? 'confirm' : 'cancel');
});
refreshPending();
