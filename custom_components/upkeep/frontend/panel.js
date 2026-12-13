class UpkeepPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode: "open"});
    this.onRequest = this.onRequest.bind(this);
  }

  set hass(hass) {
    this.homeAssistant = hass;
    if (this.menu) this.menu.hass = hass;
  }

  set narrow(narrow) {
    this.isNarrow = narrow;
    if (this.menu) this.menu.narrow = narrow;
  }

  connectedCallback() {
    if (!this.frame) {
      const style = document.createElement("style");
      style.textContent = `
        :host { display: flex; flex-direction: column; height: 100vh; height: 100dvh; min-height: 0; overflow: hidden; }
        header { display: flex; align-items: center; min-height: var(--header-height, 56px);
          gap: 12px; padding: 0 16px; box-sizing: border-box; font-size: 20px;
          font-weight: 600; background: var(--app-header-background-color, #edf1f4);
          color: var(--app-header-text-color, #17242d);
          border-bottom: 1px solid var(--divider-color, #dce4e8); }
        iframe { display: block; width: 100%; height: 0; flex: 1 1 0; min-height: 0; border: 0; background: #fff; }
      `;
      const header = document.createElement("header");
      this.menu = document.createElement("ha-menu-button");
      this.menu.hass = this.homeAssistant;
      this.menu.narrow = this.isNarrow;
      header.append(this.menu, "Upkeep");
      this.frame = document.createElement("iframe");
      this.frame.title = "Upkeep maintenance tracker";
      this.frame.src = "/api/upkeep_panel/index.html?ha=1";
      this.shadowRoot.append(style, header, this.frame);
    }
    window.addEventListener("message", this.onRequest);
  }

  disconnectedCallback() {
    window.removeEventListener("message", this.onRequest);
  }

  async onRequest(event) {
    if (event.origin !== location.origin || event.source !== this.frame.contentWindow) return;
    const request = event.data;
    if (request?.type !== "upkeep:request" || !Number.isSafeInteger(request.id)) return;
    const reply = {type: "upkeep:reply", id: request.id};
    try {
      if (!this.homeAssistant?.user?.is_admin) throw new Error("An administrator account is required.");
      const message = {type: "upkeep/request", path: request.path, method: request.method};
      if (request.data !== undefined) message.data = request.data;
      reply.result = await this.homeAssistant.callWS(message);
    } catch (error) {
      reply.error = error?.message || "Could not contact Upkeep.";
    }
    event.source.postMessage(reply, location.origin);
  }
}

if (!customElements.get("upkeep-sidebar-panel")) {
  customElements.define("upkeep-sidebar-panel", UpkeepPanel);
}
