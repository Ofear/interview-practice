class MicInput extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buffer = new Float32Array(2048);
    this.used = 0;
    this.port.onmessage = ({data}) => {
      if (this.used) this.port.postMessage(this.buffer.slice(0, this.used));
      this.used = 0;
      if (data === "check") {
        this.port.postMessage("checked");
        return;
      }
      this.port.postMessage("done");
      this.stopped = true;
    };
  }
  process(inputs) {
    if (this.stopped) return false;
    const channel = inputs[0][0];
    if (channel) {
      for (const value of channel) {
        this.buffer[this.used++] = value;
        if (this.used === this.buffer.length) {
          this.port.postMessage(this.buffer);
          this.used = 0;
        }
      }
    }
    return true;
  }
}
registerProcessor("mic-input", MicInput);
