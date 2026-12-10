# Local hosted LLM: Ollama on the host GPU

In the local `kind` deployment the "hosted LLM" is not Groq but **Ollama** running
`qwen2.5:7b-instruct` on the machine's GPU (an RTX 4000 Ada, 20 GB). The services do
not change: they call an OpenAI-compatible endpoint through M5 (`kind=llm`), exactly as they
did with Groq. Only the endpoint, the model name, one allow-list entry and one NetworkPolicy
change. Groq stays the default in `k8s/base`. The switch lives in `k8s/overlays/local`.

| What | Where |
|------|-------|
| `HOSTED_LLM_BASE_URL=http://172.18.0.100:11434/v1`, `HOSTED_LLM_MODEL=qwen2.5:7b-instruct` | `k8s/overlays/local/hosted-llm-ollama.yaml` (patch of `services-config`) |
| M5 allow-list entry `172.18.0.100` (`llm: true`, `timeout_s: 120`) | `config/tools.yaml` |
| tools → `172.18.0.100:11434` only | `k8s/overlays/local/allow-tools-ollama.yaml` |
| notional price for `qwen2.5:7b-instruct` (real spend is 0) | `config/llm_prices.yaml` |
| scorer model on the GPU (below) | `k8s/overlays/local/scorer-gpu-ollama.yaml`, `allow-scorer-ollama.yaml` |

The price is notional on purpose. It is the price of the Groq model it replaces, so the per-run
budget gate and the U4 approval dialog still trigger. No money is spent.

## The scorer (M10) on the GPU too

The fine-tuned scorer GGUF also runs in Ollama. It is the same file as release `model-v2`
(`scorer-v2b-q4.gguf`, sha256 `47ee5253…`), created as model `scorer-lora:v2`:

```bash
printf 'FROM /path/to/scorer-v2b-q4.gguf\nPARAMETER temperature 0\nPARAMETER num_ctx 4096\n' > Modelfile
OLLAMA_HOST=127.0.0.1:11434 ~/ollama/bin/ollama create scorer-lora:v2 -f Modelfile
```

Ollama applies the chat template stored in the GGUF (Qwen ChatML, the one used in training).
`k8s/overlays/local/scorer-gpu-ollama.yaml` points the scorer at the bridge and sets
`LLAMA_URL`, `SCORER_MODEL_TAG=scorer-lora:v2` and `LLAMA_MAX_INFLIGHT=3`. It also sets
`SCORER_MAX_INFLIGHT=3` on validators. `allow-scorer-ollama.yaml` lets the scorer pod reach
the bridge address only. The CPU llama.cpp sidecar stays in `k8s/base`.

Same 72 hand-checked test examples (`jobs/finetune/results/v2/`):

| v2b GGUF | MAE | within 1 pt | valid JSON | real evidence | p50 latency |
|----------|-----|-------------|------------|---------------|-------------|
| llama.cpp CPU, 4 threads | 1.179 | 64.2% | 100% | 80.6% | 4,687 ms |
| Ollama GPU (RTX 4000 Ada) | 1.254 | 63.1% | 100% | 86.1% | 463 ms |

## Why a bridge container

Rootless Docker uses `172.17.0.0/16` (bridge) and `172.18.0.0/16` (kind). Both overlap this
laptop's own addresses: the LAN `172.17.170.x` and `docker0 172.18.0.1`. So pods cannot reach
Ollama through any host IP. Without root, the way across is a Unix socket:

```
pod (tools) --TCP--> 172.18.0.100:11434  [container "ollama-proxy" on the kind network, socat]
            --unix--> ~/ollama/run/ollama.sock  [host, socat user service]
            --TCP--> 127.0.0.1:11434  [Ollama, GPU]
```

## Setup (no sudo)

```bash
# 1. Ollama standalone build in the home directory
mkdir -p ~/ollama && cd ~/ollama
curl -fsSL -o o.tar.zst https://ollama.com/download/ollama-linux-amd64.tar.zst
tar --zstd -xf o.tar.zst && rm o.tar.zst

# 2. Run it as a user service (linger is on, so it survives logout but not a reboot)
systemd-run --user --unit=ollama \
  --setenv=OLLAMA_HOST=0.0.0.0:11434 --setenv=OLLAMA_MODELS=$HOME/ollama/models \
  --setenv=OLLAMA_KEEP_ALIVE=24h --setenv=OLLAMA_NUM_PARALLEL=4 \
  --setenv=LD_LIBRARY_PATH=$HOME/ollama/lib/ollama $HOME/ollama/bin/ollama serve
OLLAMA_HOST=127.0.0.1:11434 ~/ollama/bin/ollama pull qwen2.5:7b-instruct

# 3. Bridge into the kind network
mkdir -p ~/ollama/run
systemd-run --user --unit=ollama-sock /usr/bin/socat \
  UNIX-LISTEN:$HOME/ollama/run/ollama.sock,fork,unlink-early,mode=600 TCP:127.0.0.1:11434
docker run -d --name ollama-proxy --restart unless-stopped --network kind --ip 172.18.0.100 \
  -v $HOME/ollama/run:/run/ollama alpine/socat:1.8.0.1 \
  TCP-LISTEN:11434,fork,reuseaddr UNIX-CONNECT:/run/ollama/ollama.sock

# check from the kind node
docker exec idea-validator-control-plane curl -s http://172.18.0.100:11434/api/version
```

## After a reboot

Run `scripts/local_recover.sh`. It is safe to repeat and only acts on what is broken. A
reboot on 2026-12-10 needed every one of these steps:

| Symptom | Cause | What the script does |
|---------|-------|----------------------|
| Scorer and hosted LLM calls fail | the `ollama` and `ollama-sock` user units are transient (`systemd-run`) | starts both again, restarts `ollama-proxy`, checks `172.18.0.100:11434` from the node |
| Node `NotReady`, every pod `Unknown`, kubelet logs "container runtime is down" | containerd inside the kind node hung after the restart | restarts containerd and the kubelet in the node |
| `kb` stuck in `Init:CrashLoopBackOff` ("cp: Permission denied") | the init container cannot overwrite model files left in the old pod's `emptyDir` | recreates pods in `Unknown` or with a crash-looping init container |
| `localhost:8080` answers with an empty reply | a hostPort DNAT rule for the dead ingress pod comes first in `CNI-HOSTPORT-DNAT` | deletes hostPort rules whose pod sandbox is not ready |
| ingress-nginx crash-loops: "too many open files" | `fs.inotify.max_user_instances` (128) is used up by ~28 pods plus desktop apps | prints the fix; it needs sudo: `sudo sysctl -w fs.inotify.max_user_instances=512`, kept across reboots by `/etc/sysctl.d/99-inotify.conf` |

`OLLAMA_BIND=127.0.0.1:11434 scripts/local_recover.sh` starts Ollama on loopback only, which
is all the bridge needs and keeps the unauthenticated API off the LAN.

Note: `OLLAMA_HOST=0.0.0.0` also exposes Ollama, which has no authentication, to the local
network. The bridge only needs `127.0.0.1:11434`. Use that on an untrusted network.
