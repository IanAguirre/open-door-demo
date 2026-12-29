// Session room: a direct browser-to-browser video call plus text chat.
// The server only relays short set-up messages and chat lines; video and audio
// travel straight between the two browsers.
(function () {
  'use strict';
  const room = document.getElementById('room');
  if (!room) return;

  const url = room.dataset.events;
  const csrf = room.dataset.csrf;
  const startsCall = room.dataset.offerer === '1';
  const iceServers = JSON.parse(room.dataset.ice || '[]');
  const otherName = room.dataset.other;
  const remoteVideo = document.getElementById('remote');
  const localVideo = document.getElementById('local');
  const statusLine = document.getElementById('call-status');
  const messages = document.getElementById('messages');
  const chatForm = document.getElementById('chat-form');
  const chatText = document.getElementById('chat-text');
  const micButton = document.getElementById('mic');
  const camButton = document.getElementById('cam');

  let lastSeen = Number(room.dataset.last) || 0;
  let peer = null;
  let callId = '';
  let earlyCandidates = [];
  let stream = null;
  let ended = false;
  let mediaNote = '';
  let outbox = Promise.resolve();

  function setStatus(text) {
    statusLine.textContent = text;
    statusLine.hidden = !text;
  }

  function waitingText() {
    return (mediaNote ? mediaNote + ' ' : '') + 'Waiting for ' + otherName + ' to join…';
  }

  // Messages are sent one at a time so they arrive in the order they were written.
  function post(kind, body) {
    const sent = outbox.then(function () {
      return fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
        body: JSON.stringify({ kind: kind, body: body }),
      }).then(function (response) {
        if (!response.ok) throw new Error('not sent');
        return response.json();
      });
    });
    outbox = sent.catch(function () {});
    return sent;
  }

  function signal(message) {
    post('signal', message).catch(function () {});
  }

  function addChat(text, mine, at) {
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

  function newPeer(id) {
    if (peer) {
      peer.onicecandidate = peer.ontrack = peer.onconnectionstatechange = null;
      peer.close();
    }
    callId = id;
    earlyCandidates = [];
    const connection = new RTCPeerConnection({ iceServers: iceServers });
    peer = connection;
    connection.onicecandidate = function (event) {
      if (event.candidate) signal({ type: 'candidate', call: id, candidate: event.candidate.toJSON() });
    };
    connection.ontrack = function (event) {
      remoteVideo.srcObject = event.streams[0] || new MediaStream([event.track]);
    };
    connection.onconnectionstatechange = function () {
      const state = connection.connectionState;
      if (state === 'connected') setStatus('');
      else if (state === 'connecting') setStatus('Connecting…');
      else if (state === 'disconnected') setStatus('The connection to ' + otherName + ' was interrupted. Trying to reconnect…');
      else if (state === 'failed') {
        setStatus('The connection to ' + otherName + ' was lost. Waiting for them to come back…');
        if (startsCall) startCall();
        else signal({ type: 'ready' });
      }
    };
    if (stream) {
      stream.getTracks().forEach(function (track) {
        connection.addTrack(track, stream);
      });
    }
    return connection;
  }

  async function startCall() {
    const connection = newPeer(Math.random().toString(36).slice(2));
    if (!stream) {
      connection.addTransceiver('audio', { direction: 'recvonly' });
      connection.addTransceiver('video', { direction: 'recvonly' });
    }
    const offer = await connection.createOffer();
    signal({ type: 'offer', call: callId, sdp: offer.sdp });
    await connection.setLocalDescription(offer);
  }

  async function onSignal(message) {
    if (ended) return;
    if (message.type === 'ready') {
      if (startsCall) await startCall();
      else signal({ type: 'ready' });
      return;
    }
    if (message.type === 'offer') {
      if (startsCall) return;
      const connection = newPeer(message.call);
      await connection.setRemoteDescription({ type: 'offer', sdp: message.sdp });
      const answer = await connection.createAnswer();
      signal({ type: 'answer', call: callId, sdp: answer.sdp });
      await connection.setLocalDescription(answer);
      return;
    }
    if (!peer || message.call !== callId) return;
    if (message.type === 'answer' && startsCall && peer.signalingState === 'have-local-offer') {
      await peer.setRemoteDescription({ type: 'answer', sdp: message.sdp });
      for (const candidate of earlyCandidates) await peer.addIceCandidate(candidate);
      earlyCandidates = [];
    } else if (message.type === 'candidate') {
      if (peer.remoteDescription) await peer.addIceCandidate(message.candidate);
      else earlyCandidates.push(message.candidate);
    }
  }

  function endSession(text) {
    ended = true;
    if (peer) peer.close();
    if (stream) stream.getTracks().forEach(function (track) { track.stop(); });
    remoteVideo.srcObject = null;
    chatText.disabled = true;
    chatForm.querySelector('button').disabled = true;
    micButton.disabled = camButton.disabled = true;
    setStatus(text);
  }

  // Ask for the camera first; call set-up waits for the answer, chat does not.
  const media = (async function () {
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: true });
      localVideo.srcObject = stream;
      micButton.disabled = camButton.disabled = false;
    } catch (error) {
      localVideo.hidden = true;
      mediaNote = 'Your camera and microphone are not available, so you can watch, listen and use the chat.';
    }
    if (!ended) setStatus(waitingText());
  })();
  let inbox = media;

  async function poll() {
    if (ended) return;
    try {
      const response = await fetch(url + '?after=' + lastSeen, { headers: { Accept: 'application/json' } });
      if (response.status >= 400 && response.status < 500) {
        endSession('This session has ended.');
        return;
      }
      if (response.ok) {
        const data = await response.json();
        data.events.forEach(function (event) {
          lastSeen = Math.max(lastSeen, event.id);
          if (event.kind === 'chat') {
            addChat(event.body, false, event.at);
          } else {
            inbox = inbox.then(function () { return onSignal(event.body); }).catch(function (error) {
              console.error('Call set-up problem:', error);
            });
          }
        });
      }
    } catch (error) {
      // Network hiccup: try again on the next round.
    }
    setTimeout(poll, 1500);
  }

  chatForm.addEventListener('submit', function (event) {
    event.preventDefault();
    const text = chatText.value.trim();
    if (!text || ended) return;
    chatText.value = '';
    post('chat', text).then(
      function (result) { addChat(text, true, result.at); },
      function () {
        chatText.value = text;
        setStatus('Your message could not be sent. Please try again.');
      }
    );
  });

  function toggle(button, tracks, onLabel, offLabel) {
    button.addEventListener('click', function () {
      if (!stream) return;
      const list = tracks(stream);
      const enable = !list.every(function (track) { return track.enabled; });
      list.forEach(function (track) { track.enabled = enable; });
      button.textContent = enable ? onLabel : offLabel;
    });
  }
  toggle(micButton, function (s) { return s.getAudioTracks(); }, 'Mute', 'Unmute');
  toggle(camButton, function (s) { return s.getVideoTracks(); }, 'Camera off', 'Camera on');

  messages.scrollTop = messages.scrollHeight;
  media.then(function () { signal({ type: 'ready' }); });
  poll();
})();
