const panelStatus = document.querySelector("#calendar-status");
const panelError = document.querySelector("#calendar-error");
const retryButton = document.querySelector("#calendar-retry");
const connectLink = document.querySelector("#calendar-connect");
const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content || "";

function renderEventList(target, events) {
  target.replaceChildren();
  if (!events.length) {
    const empty = document.createElement("li");
    empty.className = "event-empty";
    empty.textContent = "Nenhum evento nesta categoria.";
    target.append(empty);
    return;
  }
  for (const event of events) {
    const item = document.createElement("li");
    item.className = "event-item";
    const title = document.createElement("strong");
    title.textContent = event.summary;
    const time = document.createElement("time");
    time.textContent = event.start || "Horário não informado";
    item.append(title, time);
    if (event.importance_reasons?.length) {
      const reason = document.createElement("small");
      reason.textContent = event.importance_reasons.join(" · ");
      item.append(reason);
    }
    target.append(item);
  }
}

async function refreshCalendar(manual = false) {
  panelStatus.textContent = "Carregando eventos…";
  try {
    const response = await fetch(manual ? "/api/calendar/refresh" : "/api/calendar/events", {
      method: manual ? "POST" : "GET",
      headers: manual ? { "X-CSRF-Token": csrfToken } : {},
      credentials: "same-origin",
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Não foi possível carregar os eventos.");
    renderEventList(document.querySelector("#calendar-important"), data.important || []);
    renderEventList(document.querySelector("#calendar-secondary"), data.secondary || []);
    panelStatus.textContent = `${data.important.length} importante(s) · ${data.secondary.length} outro(s)`;
    panelError.hidden = true;
    connectLink.hidden = true;
  } catch (error) {
    panelStatus.textContent = "Agenda indisponível.";
    panelError.textContent = `${error.message} Você pode tentar novamente.`;
    panelError.hidden = false;
    connectLink.hidden = false;
  }
}

retryButton.addEventListener("click", () => refreshCalendar(true));
refreshCalendar();
