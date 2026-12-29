"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const pending = new Set(["queued", "uploading", "processing_file", "in_progress"]);
  const statusText = {
    queued: "Starting…", uploading: "Uploading recording…",
    processing_file: "Preparing recording…", in_progress: "Processing with Sign-Speak…"
  };
  let config = null, state = null, pollTimer = null;
  let revision = 0, rendered = "", initialized = false, contextRendered = "";
  let recording = null, startingRecording = false, currentVideoId = null;
  let stageSignature = "", editing = null, sessionGeneration = 0, audioURL = null;
  const seenUrgent = new Set(), seenSpeech = new Set();
  const mediaTypes = {mp4:"video/mp4", webm:"video/webm", mov:"video/quicktime"};

  function notify(message) {
    $("notice-text").textContent = message;
    $("notice").hidden = false;
  }
  function clearNotice() { $("notice").hidden = true; }

  async function request(path, options = {}) {
    const headers = Object.assign({}, options.headers || {});
    if (options.method && options.method !== "GET") headers["X-SignDesk"] = "1";
    let response;
    try {
      response = await fetch(path, Object.assign({credentials:"same-origin"}, options, {headers}));
    } catch {
      throw new Error("Cannot reach SignDesk. Check your connection and try again.");
    }
    if (!response.ok) {
      let data = {};
      try { data = await response.json(); } catch {}
      const error = new Error(data.error?.message || ("Request failed (" + response.status + ")."));
      error.status = response.status;
      throw error;
    }
    return response;
  }

  async function post(path, body = {}) {
    const generation = sessionGeneration;
    const response = await request(path, {
      method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)
    });
    const data = await response.json();
    if (generation === sessionGeneration) apply(data);
    return data;
  }

  async function run(fn) {
    clearNotice();
    try { return await fn(); }
    catch (e) {
      notify(e.message);
      if (e.status === 410) await recoverSession();
      return null;
    }
  }

  async function recoverSession() {
    try {
      sessionGeneration++;
      resetDisplay();
      const r = await request("/api/session", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({context:state?.context || "clinic", replace:true})
      });
      apply(await r.json());
      notify("Your previous conversation ended. A new conversation is ready.");
    } catch (e) { notify(e.message); }
  }

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function action(label, fn, primary=false) {
    const b = el("button", primary ? "primary" : "secondary", label);
    b.type = "button";
    b.addEventListener("click", () => run(async () => {
      b.disabled = true;
      try { await fn(); } finally { b.disabled = false; }
    }));
    return b;
  }

  function apply(data) {
    if (!data || !Array.isArray(data.messages)) return;
    revision++;
    state = data;
    renderContext();
    renderMessages();
    renderStage();
    for (const m of state.messages) {
      if (m.urgent && !seenUrgent.has(m.id)) {
        seenUrgent.add(m.id);
        $("urgent-text").textContent = m.text;
        $("urgent-banner").hidden = false;
      }
      if (m.source === "speech" && m.status === "completed" && m.draft && !seenSpeech.has(m.id)) {
        seenSpeech.add(m.id);
        const box = $("staff-text");
        if (!box.value.trim()) {
          box.value = m.text;
          updateCount();
          box.dataset.draft = m.id;
        }
      }
    }
    schedule();
  }

  function renderContext() {
    const context = state.context;
    document.querySelectorAll("[data-context]").forEach(b => {
      b.setAttribute("aria-pressed", String(b.dataset.context === context));
    });
    if (contextRendered === context) return;
    contextRendered = context;
    const c = config.contexts[context];
    $("quick-replies").replaceChildren(...c.replies.map(text => {
      const b = el("button", "", text);
      b.type = "button";
      b.addEventListener("click", () => {
        $("staff-text").value = text;
        delete $("staff-text").dataset.draft;
        updateCount();
        $("staff-text").focus();
      });
      return b;
    }));
    $("samples").replaceChildren(...c.samples.map(sample => {
      const b = el("button", "", sample.label);
      b.type = "button";
      b.addEventListener("click", () => run(() => post("/api/demo", {sample:sample.id})));
      return b;
    }));
  }

  function renderMessages() {
    const messages = state.messages;
    $("message-count").textContent = messages.length
      ? messages.length + (messages.length === 1 ? " message" : " messages")
      : "No messages yet";
    const signature = JSON.stringify([messages, editing?.id || null]);
    if (signature === rendered) return;
    rendered = signature;
    const box = $("conversation");
    const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 100;
    const oldTop = box.scrollTop;
    const focused = document.activeElement;
    const focusedMessage = focused?.closest?.("[data-message]")?.dataset.message;
    const focusedLabel = focused?.textContent;
    if (!messages.length) {
      const empty = el("div", "empty");
      const icon = el("div", "empty-icon", "↔"); icon.setAttribute("aria-hidden", "true");
      empty.append(icon, el("h3", "", "A shared space for both sides"),
        el("p", "", "The visitor can sign or type. Staff can reply in writing or by voice, then turn that reply into ASL."));
      const ol = el("ol");
      ["Visitor sends a message and checks the translation.",
       "Staff answers with a written or spoken reply.",
       "Visitor watches the reply in ASL and confirms."].forEach((t,i) => {
        const li = el("li");
        li.append(el("span","",String(i+1)), document.createTextNode(t));
        ol.append(li);
      });
      empty.append(ol); box.replaceChildren(empty); return;
    }
    const nodes = messages.map(m => {
      const card = el("article", "message " + m.role + (m.urgent ? " urgent" : ""));
      card.dataset.message = m.id;
      const meta = el("div","message-meta");
      const source = {asl:"ASL",speech:"Speech",typed:"Typed",urgent:"Quick phrase"}[m.source] || "";
      meta.append(el("strong","",(m.role === "visitor" ? "Visitor" : "Staff") + " · " + source));
      const time = el("time","",new Date(m.created_at).toLocaleTimeString([], {hour:"numeric",minute:"2-digit"}));
      time.dateTime = m.created_at; meta.append(time); card.append(meta);

      if (m.text) card.append(el("p","message-text",m.text));
      if (pending.has(m.status)) {
        const p = el("div","progress");
        const spinner = el("span","spinner"); spinner.setAttribute("aria-hidden","true");
        const signing = m.text && (m.role === "staff" || m.source === "urgent");
        const label = signing ? "Creating signed reply…" : statusText[m.status];
        p.append(spinner, el("span","",m.mode === "demo" ? "Preparing simulated response…" : label));
        card.append(p);
      }
      if (m.error) {
        card.append(el("p","message-error",m.error.message + (m.error.request_id ? " (Request " + m.error.request_id + ")" : "")));
      }
      const tags = el("div","tags");
      if (m.urgent) tags.append(el("span","tag warn","Urgent"));
      if (m.status === "canceled") tags.append(el("span","tag","Canceled"));
      if (m.source === "asl" && m.status === "completed") {
        tags.append(el("span",m.confirmed ? "tag good" : "tag warn",
          m.confirmed ? (m.original_text ? "Corrected and confirmed by visitor" : "Confirmed by visitor")
                      : "Visitor: please check this translation"));
      }
      if (m.draft) tags.append(el("span","tag warn","Staff draft — review before sending"));
      if (m.understood) tags.append(el("span","tag good","Visitor understood"));
      if (m.mode === "demo" && m.source !== "typed" && m.source !== "urgent") tags.append(el("span","tag","Simulated"));
      if (m.cleanup_warning) tags.append(el("span","tag warn","Uploaded file deletion could not be confirmed"));
      if (tags.children.length) card.append(tags);

      const actions = el("div","message-actions");
      const base = "/api/messages/" + m.id;
      if (pending.has(m.status)) actions.append(action("Cancel",() => post(base + "/cancel")));
      if (m.source === "asl" && m.status === "completed") {
        if (!m.confirmed) actions.append(action("That's correct",() => post(base + "/confirm",{action:"confirm"}),true));
        actions.append(action("Edit translation",async () => {
          editing = {id:m.id,value:m.text}; rendered = ""; renderMessages();
          document.getElementById("edit-" + m.id)?.focus();
        }));
      }
      if (m.role === "visitor" && m.status === "completed" && m.confirmed) {
        actions.append(action("Play aloud",() => speak(m)));
      }
      if (m.has_video && m.status === "completed") {
        actions.append(action("Watch signing",async () => showVideo(m,true)));
      }
      if (m.status === "completed" && m.role === "staff" && !m.draft && !m.understood) {
        actions.append(action("I understand",() => post(base + "/confirm",{action:"understood"})));
      }
      if (m.draft && m.status === "completed") {
        actions.append(action("Review transcript",async () => {
          $("staff-text").value = m.text; $("staff-text").dataset.draft = m.id;
          updateCount(); $("staff-text").focus();
        }));
      }
      const canSign = (m.role === "staff" || m.source === "urgent") && m.text &&
        !pending.has(m.status) && !m.sign_completed;
      if (canSign) {
        const retry = m.status === "failed" || m.status === "canceled";
        actions.append(action(m.draft ? "Send transcript as ASL" : retry ? "Retry signing" : "Show in ASL",
          () => post(base + "/sign",{avatar:$("avatar").value})));
      }
      if (editing && editing.id === m.id) {
        const edit = el("div","editor");
        const label = el("label","","Correct the visitor's message");
        const area = el("textarea");
        area.rows = 3; area.maxLength = 4000; area.value = editing.value;
        area.id = "edit-" + m.id; label.htmlFor = area.id;
        area.addEventListener("input",() => { editing.value = area.value; });
        const buttons = el("div","message-actions");
        buttons.append(action("Save and confirm",async () => {
          const value = area.value;
          editing = null;
          try {
            await post(base + "/confirm",{action:"confirm",text:value});
          } catch (e) {
            editing = {id:m.id,value};
            throw e;
          } finally { rendered = ""; renderMessages(); }
        }),action("Cancel",async () => { editing = null; rendered = ""; renderMessages(); }));
        edit.append(label,area,buttons); card.append(edit);
      }
      if (actions.children.length) card.append(actions);
      return card;
    });
    box.replaceChildren(...nodes);
    if (atBottom) box.scrollTop = box.scrollHeight; else box.scrollTop = oldTop;
    if (focusedMessage) {
      const card = box.querySelector('[data-message="' + focusedMessage + '"]');
      if (card) {
        const target = editing?.id === focusedMessage ? card.querySelector("textarea") :
          Array.from(card.querySelectorAll("button")).find(b => b.textContent === focusedLabel);
        if (target) {
          target.focus({preventScroll:true});
          if (target.tagName === "TEXTAREA") target.setSelectionRange(target.value.length,target.value.length);
        }
      }
    }
  }


  function showVideo(m, manual=false) {
    currentVideoId = m.id;
    const video = $("sign-video");
    video.src = "/api/messages/" + m.id + "/video?v=" + Date.now();
    video.hidden = false;
    $("sign-placeholder").hidden = true;
    $("video-caption").hidden = false;
    $("video-caption").textContent = m.text;
    $("slow").disabled = false;
    $("reload-video").hidden = false;
    video.muted = true;
    video.playbackRate = $("slow").getAttribute("aria-pressed") === "true" ? .7 : 1;
    video.play().catch(() => {});
    const rect = video.getBoundingClientRect();
    const outside = rect.top < 0 || rect.bottom > window.innerHeight;
    if (outside && !document.getElementById("edit-" + m.id)) video.scrollIntoView({
      behavior:matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
      block:"nearest"
    });
  }

  function renderStage() {
    const signed = state.messages.filter(m => (m.role === "staff" || m.source === "urgent") && m.text && !m.draft);
    const m = signed[signed.length-1];
    if (!m) return;
    const sig = JSON.stringify([m.id,m.status,m.text,m.has_video]);
    if (sig === stageSignature) return;
    stageSignature = sig;
    if (m.has_video && m.status === "completed") { showVideo(m); return; }
    const video = $("sign-video");
    video.pause(); video.removeAttribute("src"); video.load(); video.hidden = true;
    currentVideoId = null;
    $("sign-placeholder").hidden = false;
    $("video-caption").hidden = true;
    $("slow").disabled = true;
    $("reload-video").hidden = true;
    let title = "Message";
    if (pending.has(m.status)) title = m.mode === "demo" ? "Preparing demo reply…" : "Creating signed reply…";
    else if (m.mode === "demo" && m.demo_note) title = "Demo reply — no signing video";
    else if (m.status === "failed" || m.status === "canceled") title = "Signing unavailable — read the message";
    else if (m.urgent) title = "Urgent message";
    $("sign-title").textContent = title;
    $("sign-caption").textContent = m.text;
  }

  function schedule() {
    clearTimeout(pollTimer);
    if (state?.messages.some(m => pending.has(m.status))) pollTimer = setTimeout(poll,800);
  }

  async function poll() {
    const rev = revision, gen = sessionGeneration;
    try {
      const r = await request("/api/session");
      const data = await r.json();
      if (gen !== sessionGeneration) return;
      if (rev === revision) apply(data); else schedule();
    } catch (e) {
      if (gen !== sessionGeneration) return;
      if (e.status === 410) { await recoverSession(); return; }
      notify(e.message);
      clearTimeout(pollTimer);
      pollTimer = setTimeout(poll,3000);
    }
  }

  function requireConsent() {
    if ($("consent").checked) return true;
    notify("Check the consent box before recording or uploading.");
    $("consent").focus();
    return false;
  }

  async function upload(blob,mime,kind) {
    if (!requireConsent()) return;
    if (blob.size > config.max_upload_bytes) throw new Error("Choose a file smaller than 20 MB.");
    if (!blob.size) throw new Error("The recording is empty. Please try again.");
    const query = new URLSearchParams({kind,consent:"yes",model:$("model").value});
    const generation = sessionGeneration;
    const r = await request("/api/recognize?" + query,{method:"POST",headers:{"Content-Type":mime},body:blob});
    const data = await r.json();
    if (generation === sessionGeneration) apply(data);
  }

  function stopStream(stream) { if (stream) stream.getTracks().forEach(t => t.stop()); }

  async function toggleRecording(kind) {
    if (recording) {
      if (recording.kind === kind) {
        if (recording.recorder.state !== "inactive") recording.recorder.stop();
      } else throw new Error("Finish the current recording first.");
      return;
    }
    if (startingRecording || !requireConsent()) return;
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      throw new Error("Recording needs a supported browser and a secure HTTPS connection. You can upload a video or type instead.");
    }
    startingRecording = true;
    let stream;
    const generation = sessionGeneration;
    try {
      stream = await navigator.mediaDevices.getUserMedia(kind === "asl"
        ? {video:{width:{ideal:640},height:{ideal:480},frameRate:{ideal:30}},audio:false}
        : {audio:true});
      if (generation !== sessionGeneration) { stopStream(stream); return; }
      const candidates = kind === "asl"
        ? ["video/webm;codecs=vp8","video/webm","video/mp4"]
        : ["audio/webm;codecs=opus","audio/webm","audio/mp4","audio/ogg"];
      const supported = candidates.find(t => MediaRecorder.isTypeSupported(t));
      const recorder = new MediaRecorder(stream,supported ? {mimeType:supported} : undefined);
      const chunks = [];
      const started = Date.now();
      const rec = {kind,recorder,stream,discard:false,timer:null};
      recording = rec;
      recorder.addEventListener("dataavailable",e => { if (e.data.size) chunks.push(e.data); });
      recorder.addEventListener("error",() => { rec.discard = true; notify("Recording failed. Please try again."); });
      recorder.addEventListener("stop",async () => {
        clearInterval(rec.timer);
        stopStream(stream);
        if (recording === rec) recording = null;
        resetRecordingUI();
        if (rec.discard || generation !== sessionGeneration) return;
        const mime = (recorder.mimeType || supported || chunks[0]?.type || "").split(";")[0];
        await run(() => upload(new Blob(chunks,{type:mime}),mime,kind));
      });
      if (kind === "asl") {
        $("camera").srcObject = stream;
        $("camera").hidden = false;
        $("camera-placeholder").hidden = true;
        $("record-timer").hidden = false;
        $("record-timer").textContent = "00:00 / 00:30";
        $("record").textContent = "Stop and translate";
        $("record").classList.add("recording");
        $("discard").hidden = false;
      } else {
        $("dictate").textContent = "Stop recording";
        $("dictate").classList.add("recording");
      }
      recorder.start(250);
      rec.timer = setInterval(() => {
        const seconds = Math.floor((Date.now()-started)/1000);
        $("record-timer").textContent = "00:" + String(Math.min(seconds,30)).padStart(2,"0") + " / 00:30";
        if (seconds >= 30 && recorder.state !== "inactive") recorder.stop();
      },250);
    } catch (e) {
      stopStream(stream); recording = null; resetRecordingUI();
      if (e.name === "NotAllowedError") throw new Error("Camera or microphone permission was denied. Allow access in your browser, or upload a clip.");
      if (e.name === "NotFoundError") throw new Error("No camera or microphone was found. Upload a clip or type your message.");
      throw e;
    } finally { startingRecording = false; }
  }

  function resetRecordingUI() {
    $("camera").srcObject = null; $("camera").hidden = true;
    $("camera-placeholder").hidden = true; $("camera-placeholder").hidden = false;
    $("record-timer").hidden = true;
    $("record").textContent = "Start signing"; $("record").classList.remove("recording");
    $("discard").hidden = true;
    $("dictate").textContent = "Record speech"; $("dictate").classList.remove("recording");
  }

  function discardRecording() {
    if (recording) {
      recording.discard = true;
      if (recording.recorder.state !== "inactive") recording.recorder.stop();
      stopStream(recording.stream);
    }
  }

  async function speak(m) {
    const generation = sessionGeneration;
    const r = await request("/api/messages/" + m.id + "/speak",{
      method:"POST",headers:{"Content-Type":"application/json"},body:"{}"
    });
    if (generation !== sessionGeneration) return;
    if ((r.headers.get("Content-Type") || "").includes("application/json")) {
      const data = await r.json(); notify(data.message); return;
    }
    const blob = await r.blob();
    if (generation !== sessionGeneration) return;
    if (audioURL) URL.revokeObjectURL(audioURL);
    audioURL = URL.createObjectURL(blob);
    const audio = $("audio"); audio.src = audioURL; audio.hidden = false;
    audio.play().catch(() => {});
  }

  function updateCount() { $("staff-count").textContent = $("staff-text").value.length + " / 1000"; }

  function resetDisplay() {
    clearTimeout(pollTimer);
    discardRecording();
    editing = null; rendered = ""; contextRendered = ""; stageSignature = ""; currentVideoId = null;
    seenUrgent.clear(); seenSpeech.clear();
    $("urgent-banner").hidden = true;
    $("visitor-text").value = ""; $("staff-text").value = "";
    delete $("staff-text").dataset.draft; updateCount();
    $("consent").checked = false;
    const v = $("sign-video"); v.pause(); v.removeAttribute("src"); v.load(); v.hidden = true;
    $("sign-placeholder").hidden = false; $("video-caption").hidden = true;
    $("sign-title").textContent = "Signed replies appear here";
    $("sign-caption").textContent = "Choose a quick reply or write your own.";
    $("slow").disabled = true; $("reload-video").hidden = true;
    $("audio").pause(); $("audio").removeAttribute("src"); $("audio").hidden = true;
    if (audioURL) { URL.revokeObjectURL(audioURL); audioURL = null; }
  }

  async function endSession() {
    clearTimeout(pollTimer);
    sessionGeneration++;
    resetDisplay();
    try {
      await request("/api/session",{method:"DELETE"});
    } catch (e) {
      if (e.status !== 410) throw e;
    }
    await post("/api/session",{context:state?.context || "clinic"});
  }

  function toggleSetting(id) {
    const button = $(id);
    button.addEventListener("click",() => {
      const on = button.getAttribute("aria-pressed") !== "true";
      button.setAttribute("aria-pressed",String(on));
      if (id === "contrast") document.body.classList.toggle("contrast",on);
      else document.documentElement.style.setProperty("--scale",on ? "1.2" : "1");
    });
  }

  async function init() {
    try {
      config = await (await request("/api/config")).json();
      $("mode").textContent = config.mode === "live" ? "Live Sign-Speak API" : "Demo mode";
      $("mode").classList.toggle("live",config.mode === "live");
      $("demo-banner").hidden = config.mode !== "demo";
      $("demo-samples").hidden = config.mode !== "demo";
      try {
        apply(await (await request("/api/session")).json());
      } catch (e) {
        if (e.status !== 410) throw e;
        await post("/api/session",{context:"clinic"});
      }
      initialized = true;
      try {
        const avatars = await (await request("/api/avatars")).json();
        for (const a of avatars.data) {
          const label = a.name.replace(" (v2, replaceable background)", " (v2)");
          const option = el("option","",label); option.value = a.id; option.title = a.name; $("avatar").append(option);
        }
      } catch (e) { notify("Could not load signing avatars. " + e.message); }
    } catch (e) {
      $("mode").textContent = "Unavailable";
      notify(e.message);
    }
  }

  $("notice-close").addEventListener("click",clearNotice);
  $("urgent-close").addEventListener("click",() => { $("urgent-banner").hidden = true; });
  toggleSetting("text-size"); toggleSetting("contrast");
  $("record").addEventListener("click",() => run(() => toggleRecording("asl")));
  $("dictate").addEventListener("click",() => run(() => toggleRecording("speech")));
  $("discard").addEventListener("click",discardRecording);
  $("video-file").addEventListener("change",() => {
    const file = $("video-file").files[0];
    $("video-file").value = "";
    if (!file) return;
    run(async () => {
      const mime = file.type || mediaTypes[file.name.split(".").pop().toLowerCase()] || "";
      await upload(file,mime,"asl");
    });
  });
  let sendingVisitor = false;
  $("visitor-form").addEventListener("submit",e => {
    e.preventDefault();
    if (sendingVisitor) return;
    run(async () => {
      sendingVisitor = true;
      try {
        await post("/api/messages",{role:"visitor",text:$("visitor-text").value,sign:false});
        $("visitor-text").value = "";
      } finally { sendingVisitor = false; }
    });
  });
  let sending = false;
  $("staff-form").addEventListener("submit",e => {
    e.preventDefault();
    if (sending) return;
    run(async () => {
      sending = true; $("send-staff").disabled = true;
      try {
        const box = $("staff-text"), draft = box.dataset.draft;
        if (draft) {
          if (!$("text-only").checked) {
            await post("/api/messages/" + draft + "/sign",{text:box.value,avatar:$("avatar").value});
          } else {
            await post("/api/messages/" + draft + "/send-text",{text:box.value});
          }
        } else {
          await post("/api/messages",{
            role:"staff",text:box.value,sign:!$("text-only").checked,
            avatar:$("text-only").checked ? "" : $("avatar").value
          });
        }
        box.value = ""; delete box.dataset.draft; updateCount();
      } finally { sending = false; $("send-staff").disabled = false; }
    });
  });
  $("staff-text").addEventListener("input",updateCount);
  document.querySelectorAll("[data-context]").forEach(b => b.addEventListener("click",() => {
    if (initialized) run(() => post("/api/context",{context:b.dataset.context}));
  }));
  document.querySelectorAll("[data-urgent]").forEach(b => b.addEventListener("click",() => run(async () => {
    if (!initialized) throw new Error("SignDesk is still connecting.");
    const data = await post("/api/urgent",{phrase:b.dataset.urgent});
    const m = data.messages.find(x => x.id === data.message_id);
    if (m && m.urgent) window.scrollTo({top:0,behavior:"auto"});
  })));
  $("slow").addEventListener("click",() => {
    const slow = $("slow").getAttribute("aria-pressed") !== "true";
    $("slow").setAttribute("aria-pressed",String(slow));
    $("sign-video").playbackRate = slow ? .7 : 1;
  });
  $("sign-video").addEventListener("loadedmetadata",() => {
    $("sign-video").playbackRate = $("slow").getAttribute("aria-pressed") === "true" ? .7 : 1;
  });
  $("reload-video").addEventListener("click",() => {
    const m = state?.messages.find(x => x.id === currentVideoId);
    if (m) showVideo(m);
  });
  $("sign-video").addEventListener("error",() => {
    if (currentVideoId) notify("The signing video could not load. Select Reload video to try again.");
  });
  $("end").addEventListener("click",() => {
    if (state?.messages.length || recording) $("confirm-dialog").showModal();
  });
  $("dialog-cancel").addEventListener("click",() => $("confirm-dialog").close());
  $("dialog-confirm").addEventListener("click",() => {
    $("confirm-dialog").close(); run(endSession);
  });
  window.addEventListener("pagehide",discardRecording);
  init();
})();
