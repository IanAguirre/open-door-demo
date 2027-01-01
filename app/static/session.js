// Chat on the session page. New messages from the other person are fetched every few seconds.
(function () {
  'use strict';
  const chat = document.getElementById('chat');
  if (!chat) return;

  const url = chat.dataset.events;
  const csrf = chat.dataset.csrf;
  const messages = document.getElementById('messages');
  const form = document.getElementById('chat-form');
  const input = document.getElementById('chat-text');
  const problem = document.getElementById('chat-problem');
  let lastSeen = Number(chat.dataset.last) || 0;
  let ended = false;

  function showProblem(text) {
    problem.textContent = text;
    problem.hidden = !text;
  }

  function addMessage(text, mine, at) {
    const line = document.createElement('p');
    line.className = 'msg ' + (mine ? 'mine' : 'theirs');
    const body = document.createElement('span');
    body.textContent = text;
    const time = document.createElement('time');
    time.textContent = at;
    line.append(body, time);
    messages.append(line);
    messages.scrollTop = messages.scrollHeight;
  }

  function endChat() {
    ended = true;
    input.disabled = true;
    form.querySelector('button').disabled = true;
    showProblem('This session has ended, so the chat is closed.');
  }

  async function poll() {
    if (ended) return;
    try {
      const response = await fetch(url + '?after=' + lastSeen, { headers: { Accept: 'application/json' } });
      if (response.status >= 400 && response.status < 500) {
        endChat();
        return;
      }
      if (response.ok) {
        const data = await response.json();
        data.events.forEach(function (event) {
          lastSeen = Math.max(lastSeen, event.id);
          addMessage(event.body, false, event.at);
        });
      }
    } catch (error) {
      // Network hiccup: try again on the next round.
    }
    setTimeout(poll, 3000);
  }

  form.addEventListener('submit', async function (event) {
    event.preventDefault();
    const text = input.value.trim();
    if (!text || ended) return;
    input.value = '';
    showProblem('');
    try {
      const response = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
        body: JSON.stringify({ body: text }),
      });
      if (!response.ok) throw new Error('not sent');
      addMessage(text, true, (await response.json()).at);
    } catch (error) {
      input.value = text;
      showProblem('Your message could not be sent. Please try again.');
    }
  });

  messages.scrollTop = messages.scrollHeight;
  poll();
})();
