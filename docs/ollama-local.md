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

The price is notional on purpose. It is the price of the Groq model it replaces, so the per-run
budget gate and the U4 approval dialog still trigger. No money is spent.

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

After a reboot, run steps 2 and 3 again (the `ollama-proxy` container restarts by itself
once the socket service is back).

Note: `OLLAMA_HOST=0.0.0.0` also exposes Ollama, which has no authentication, to the local
network. The bridge only needs `127.0.0.1:11434`. Use that on an untrusted network.
