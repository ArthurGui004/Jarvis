const csrf = document.querySelector('meta[name="csrf-token"]')?.content;
const pendingPanel = document.querySelector('#pending-action');
const messageForm = document.querySelector('#message-form');
const messageInput = document.querySelector('#message-input');
const voiceStatus = document.querySelector('#voice-status');
const messages = document.querySelector('#conversation-messages');
const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
let pendingId = null;
let activeRecognition = null;
let lastFailedMessage = null;

function setVoiceStatus(state, message) {
  if (!voiceStatus) return;
  voiceStatus.dataset.state = state;
  voiceStatus.textContent = message;
}

function addMessage(label, text, kind) {
  const item = document.createElement('article');
  item.className = `message message-${kind}`;
  const heading = document.createElement('strong');
  heading.textContent = label;
  const body = document.createElement('p');
  body.textContent = text;
  item.append(heading, body);
  messages?.append(item);
}

function showResearchSources(sources) {
  if (!Array.isArray(sources) || !sources.length) return;
  const section = document.createElement('section');
  section.className = 'research-sources';
  const heading = document.createElement('strong');
  heading.textContent = 'Fontes consultadas';
  const list = document.createElement('ul');
  for (const source of sources) {
    if (!source || typeof source.title !== 'string' || typeof source.url !== 'string') continue;
    let parsed;
    try { parsed = new URL(source.url); } catch { continue; }
    if (parsed.protocol !== 'https:') continue;
    const item = document.createElement('li');
    const link = document.createElement('a');
    link.href = parsed.href;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.textContent = source.title;
    item.append(link);
    list.append(item);
  }
  if (list.childElementCount) {
    section.append(heading, list);
    messages?.append(section);
  }
}

function showProjectChoices(matches) {
  const container = document.createElement('section');
  container.className = 'project-choices';
  const heading = document.createElement('strong');
  heading.textContent = 'Escolha o projeto pelo caminho:';
  container.append(heading);
  for (const match of matches) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'project-choice';
    button.textContent = `${match.name} — ${match.path}`;
    button.addEventListener('click', async () => {
      button.disabled = true;
      try {
        const response = await fetch('/api/projects/open', {
          method: 'POST',
          headers: { 'content-type': 'application/json', 'x-csrf-token': csrf },
          body: JSON.stringify({ name: match.name, path: match.path }),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || 'Não foi possível preparar a abertura.');
        pendingId = data.pending_action.id;
        pendingPanel.hidden = false;
        document.querySelector('#action-description').textContent = data.pending_action.description;
        document.querySelector('#action-target').textContent = JSON.stringify(data.pending_action.target);
        document.querySelector('#action-status').textContent = 'Confira o projeto e confirme para abrir.';
        container.remove();
      } catch (error) {
        button.disabled = false;
        setVoiceStatus('error', error.message || 'Falha ao selecionar o projeto.');
      }
    });
    container.append(button);
  }
  messages?.append(container);
}

function speakReply(text) {
  if (!('speechSynthesis' in window) || !window.SpeechSynthesisUtterance) return false;
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = 'pt-BR';
  window.speechSynthesis.speak(utterance);
  return true;
}

async function refreshPending() {
  if (!pendingPanel) return;
  try {
    const response = await fetch('/api/conversation/pending');
    if (!response.ok) throw new Error('Não foi possível consultar a ação pendente.');
    const data = await response.json();
    const action = data.pending_action;
    pendingId = action?.id ?? null;
    pendingPanel.hidden = !action;
    if (action) {
      document.querySelector('#action-description').textContent = action.description;
      document.querySelector('#action-target').textContent = JSON.stringify(action.target);
    }
  } catch (error) {
    setVoiceStatus('error', error.message || 'Falha ao consultar a confirmação.');
  }
}

async function resolvePending(decision, expectedId = pendingId) {
  if (!expectedId || expectedId !== pendingId) {
    setVoiceStatus('error', 'A ação pendente mudou. Confira os detalhes antes de responder.');
    await refreshPending();
    return false;
  }
  try {
    const response = await fetch('/api/conversation/confirmation', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-csrf-token': csrf },
      body: JSON.stringify({ action_id: expectedId, decision }),
    });
    const data = await response.json();
    const status = document.querySelector('#action-status');
    status.textContent = response.ok
      ? (decision === 'confirm' ? 'Ação autorizada.' : 'Ação cancelada.')
      : (data.detail || 'Não foi possível resolver a ação.');
    if (!response.ok) setVoiceStatus('error', status.textContent);
    await refreshPending();
    return response.ok;
  } catch {
    setVoiceStatus('error', 'Não foi possível enviar a confirmação. A ação continua pendente; tente novamente.');
    document.querySelector('#action-status').textContent = 'Falha de conexão. Use os botões para tentar novamente.';
    return false;
  }
}

async function submitMessage(text) {
  const message = text.trim();
  if (!message) {
    setVoiceStatus('error', 'Digite ou fale uma mensagem antes de enviar.');
    messageInput?.focus();
    return;
  }
  document.querySelector('#retry-message').hidden = true;
  setVoiceStatus('processing', 'Processando sua mensagem…');
  addMessage('Você', message, 'user');
  try {
    const response = await fetch('/api/conversation', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-csrf-token': csrf },
      body: JSON.stringify({ message }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Não foi possível processar a mensagem.');
    lastFailedMessage = null;
    addMessage('Jarvis', data.reply, 'assistant');
    if (data.research?.sources) showResearchSources(data.research.sources);
    if (data.pending_action) {
      pendingId = data.pending_action.id;
      pendingPanel.hidden = false;
      document.querySelector('#action-description').textContent = data.pending_action.description;
      document.querySelector('#action-target').textContent = JSON.stringify(data.pending_action.target);
    } else if (data.project_error) {
      addMessage('Jarvis', data.project_error, 'assistant');
      if (Array.isArray(data.project_matches) && data.project_matches.length > 1) {
        showProjectChoices(data.project_matches);
      }
    }
    if (!speakReply(data.reply)) setVoiceStatus('idle', 'Resposta exibida. Áudio não disponível neste navegador.');
    else setVoiceStatus('idle', 'Resposta pronta. Você pode continuar por voz ou texto.');
  } catch (error) {
    lastFailedMessage = message;
    document.querySelector('#retry-message').hidden = false;
    setVoiceStatus('error', error.message || 'Falha ao conversar. Você ainda pode digitar e tentar novamente.');
  }
}

function startRecognition(mode) {
  if (!SpeechRecognition) {
    setVoiceStatus('error', 'Reconhecimento de voz sem suporte ou permissão. Digite sua mensagem ou use os botões Confirmar/Cancelar.');
    messageInput?.focus();
    return;
  }
  if (activeRecognition) return;
  const capturedPendingId = mode === 'confirmation' ? pendingId : null;
  if (mode === 'confirmation' && !capturedPendingId) {
    setVoiceStatus('error', 'Não há ação pendente para confirmar ou cancelar.');
    return;
  }
  const recognition = new SpeechRecognition();
  activeRecognition = recognition;
  recognition.lang = 'pt-BR';
  recognition.interimResults = true;
  recognition.maxAlternatives = 1;
  let finalTranscript = '';
  let recognitionFailed = false;
  recognition.onstart = () => setVoiceStatus('listening', mode === 'confirmation' ? 'Escutando: diga Confirmar ou Cancelar.' : 'Escutando sua mensagem…');
  recognition.onresult = (event) => {
    let current = '';
    finalTranscript = '';
    for (let index = 0; index < event.results.length; index += 1) {
      const result = event.results[index];
      current += result[0].transcript;
      if (result.isFinal) finalTranscript += result[0].transcript;
    }
    if (mode === 'message' && messageInput) messageInput.value = current;
    if (mode === 'confirmation') setVoiceStatus('listening', `Reconhecido: ${current}`);
  };
  recognition.onerror = (event) => {
    recognitionFailed = true;
    const reason = event.error === 'not-allowed' ? 'Permissão de microfone negada.' : `Erro de voz: ${event.error}.`;
    setVoiceStatus('error', `${reason} Você pode continuar digitando.`);
  };
  recognition.onend = async () => {
    activeRecognition = null;
    if (recognitionFailed) return;
    const command = finalTranscript.trim().toLocaleLowerCase('pt-BR').replace(/[.!?]+$/u, '');
    if (mode === 'confirmation') {
      if (command === 'confirmar' || command === 'cancelar') {
        setVoiceStatus('processing', 'Processando confirmação…');
        await resolvePending(command === 'confirmar' ? 'confirm' : 'cancel', capturedPendingId);
      } else if (command) {
        setVoiceStatus('error', 'Comando não reconhecido. Diga exatamente Confirmar ou Cancelar.');
      } else {
        setVoiceStatus('idle', 'Nenhum comando reconhecido. Use os botões ou tente novamente.');
      }
      return;
    }
    if (finalTranscript.trim()) await submitMessage(finalTranscript);
    else setVoiceStatus('idle', 'Nenhuma fala reconhecida. Digite ou tente novamente.');
  };
  try {
    recognition.start();
  } catch (error) {
    activeRecognition = null;
    setVoiceStatus('error', error.message || 'Não foi possível iniciar o microfone. Digite para continuar.');
  }
}

document.querySelector('#confirm-action')?.addEventListener('click', () => resolvePending('confirm'));
document.querySelector('#cancel-action')?.addEventListener('click', () => resolvePending('cancel'));
document.querySelector('#voice-action')?.addEventListener('click', () => startRecognition('confirmation'));
document.querySelector('#voice-input')?.addEventListener('click', () => startRecognition('message'));
document.querySelector('#retry-message')?.addEventListener('click', () => {
  if (lastFailedMessage) void submitMessage(lastFailedMessage);
});
document.querySelector('#shutdown-app')?.addEventListener('click', async () => {
  const status = document.querySelector('#shutdown-status');
  if (!window.confirm('Encerrar o servidor Jarvis? Isso desconectará esta interface.')) return;
  status.textContent = 'Encerrando o servidor…';
  try {
    const response = await fetch('/api/shutdown', {
      method: 'POST',
      headers: { 'x-csrf-token': csrf },
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Não foi possível encerrar o servidor.');
    status.textContent = 'Servidor encerrado. Você pode fechar esta aba.';
  } catch (error) {
    status.textContent = error.message || 'Não foi possível encerrar o servidor. Use Ctrl+C no terminal.';
  }
});
messageForm?.addEventListener('submit', (event) => {
  event.preventDefault();
  void submitMessage(messageInput?.value || '');
});

if (!SpeechRecognition) setVoiceStatus('idle', 'Microfone indisponível ou sem suporte. Use o campo de texto; a confirmação também tem botões.');
refreshPending();
