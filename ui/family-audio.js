const FAMILY_AUDIO = {
  package: [[180, 0.16, "square", 0.12, -60], [510, 0.09, "triangle", 0.08, 40]],
  interaction: [[440, 0.14, "triangle", 0.1, 220], [660, 0.2, "sine", 0.08, 120]],
  framework: [[392, 0.22, "triangle", 0.1, 90], [588, 0.34, "sine", 0.08, 80]],
  devkit: [[110, 0.6, "sawtooth", 0.15, 18], [165, 0.45, "triangle", 0.08, 12]],
  refuse: [[72, 0.35, "sawtooth", 0.2, -28]],
};

class FamilyAudio {
  constructor() {
    this.ctx = null;
    this.master = null;
    this.enabled = false;
  }

  get on() {
    return this.enabled;
  }

  toggle() {
    this.enabled = !this.enabled;
    if (this.enabled) this.start();
    else this.stop();
    return this.enabled;
  }

  start() {
    if (this.ctx) {
      void this.ctx.resume();
      if (this.master) this.master.gain.value = 0.16;
      return;
    }
    const Context = window.AudioContext || window.webkitAudioContext;
    if (!Context) return;
    this.ctx = new Context();
    this.master = this.ctx.createGain();
    this.master.gain.value = 0.16;
    this.master.connect(this.ctx.destination);
    const osc = this.ctx.createOscillator();
    const filter = this.ctx.createBiquadFilter();
    const hum = this.ctx.createGain();
    osc.type = "sawtooth";
    osc.frequency.value = 46;
    filter.type = "lowpass";
    filter.frequency.value = 180;
    hum.gain.value = 0.075;
    osc.connect(filter).connect(hum).connect(this.master);
    osc.start();
    void this.ctx.resume();
  }

  stop() {
    if (this.master) this.master.gain.value = 0;
    if (this.ctx) void this.ctx.suspend();
  }

  tone(freq, duration, type, gain = 0.16, slide = 0) {
    if (!this.enabled || !this.ctx || !this.master) return;
    const now = this.ctx.currentTime;
    const osc = this.ctx.createOscillator();
    const amp = this.ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, now);
    if (slide !== 0) osc.frequency.exponentialRampToValueAtTime(Math.max(20, freq + slide), now + duration);
    amp.gain.setValueAtTime(gain, now);
    amp.gain.exponentialRampToValueAtTime(0.0001, now + duration);
    osc.connect(amp).connect(this.master);
    osc.start(now);
    osc.stop(now + duration);
  }

  play(method) {
    for (const [freq, duration, type, gain, slide] of FAMILY_AUDIO[method] || []) {
      this.tone(freq, duration, type, gain, slide);
    }
  }

  package(name, method = "package") {
    if (name) this.play(method);
    return this.enabled;
  }

  interaction(kind = "interaction") {
    this.play(kind === "refuse" ? "refuse" : "interaction");
    return this.enabled;
  }

  framework() {
    this.play("framework");
    return this.enabled;
  }

  devkit() {
    this.play("devkit");
    return this.enabled;
  }
}

window.PopitAudio = new FamilyAudio();
