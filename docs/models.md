# Models

A file names its models like this, here six agents with one model on your own computer:

```json
"agents": {"local/qwen3:8b": 6}
```

`model-experiments help models` lists the models that you can use now, with prices.

## On your own computer

Start [Ollama](https://ollama.com), get a model with `ollama pull qwen3:8b`, and run `examples/local.json`.

LM Studio, vLLM, llama.cpp, or Ollama on another computer work too. Say where the server is, with the port it uses:

```bash
export MODEL_EXPERIMENTS_LOCAL_MODEL=http://ADDRESS:11434/v1
export MODEL_EXPERIMENTS_LOCAL_KEY=...        # only if that server wants a key
```

## With an API key

1. Set the key of the company as an environment variable, and write the company in front of the model, such as `anthropic/claude-haiku-5-5`:

   | Company | Written as | Variable |
   |---|---|---|
   | Anthropic | `anthropic` | `ANTHROPIC_API_KEY` |
   | OpenAI | `openai` | `OPENAI_API_KEY` |
   | Google | `gemini` | `GEMINI_API_KEY` |
   | DeepSeek | `deepseek` | `DEEPSEEK_API_KEY` |
   | Moonshot | `moonshot` | `MOONSHOT_API_KEY` |
   | Z.ai | `zai` | `ZAI_API_KEY` |

2. Set a limit in US dollars with `--usd 5`: the most that all of it may cost. No paid call is made without one. A file can also hold a limit for each run:

   ```json
   "settings": {"caps": {"usd": {"anthropic": 5}}}
   ```

**Claude subscriptions.** The engine does not sign in to them. The monthly API credits of the Max, Ultra and Team plans can pay for an Anthropic API key, and that key works here.
[Ways to take part](researchers.md#ways-to-take-part) has the details.

## Reasoning from step to step

In one turn an agent can act several times, step by step. Claude, GPT-5.6 and later, Gemini, Kimi and GLM go on from their own reasoning in the step before. Other models, and all models on Bedrock or your own computer, see only what they answered.

To turn it off, write `"settings": {"keep_reasoning": false}` in the file. The log keeps the text of every step either way.

## Several servers of your own

Give each one a name:

```bash
model-experiments servers add big http://10.0.0.4:8000/v1 --key-env BIG_KEY
```

Then put the name after the model: `"agents": {"local/llama-3.3-70b@big": 6}`. The key is never written down, only the name of the variable that holds it.

`--settings '{"top_p": 0.9}'` sets how that server samples. It takes `temperature`, `top_p`, `top_k`, `min_p`, `seed`, `stop` and the penalties. Anything else your server understands goes in `extra`:

```json
{"extra": {"chat_template_kwargs": {"enable_thinking": false}}}
```

Agents can have their own: `"agents": [{"model": "local/llama-3.3-70b@big", "count": 6, "temperature": 0.7}]`.

## OpenAI's models on Azure

Write `azure/` in front of the model.

```bash
export AZURE_OPENAI_ENDPOINT=https://NAME.openai.azure.com
export AZURE_OPENAI_API_KEY=...
export AZURE_OPENAI_DEPLOYMENTS="gpt-6.2-sol=my-deployment"     # only if a deployment is not named after its model
```

Your limit is counted with OpenAI's list prices, so check Azure's own bill.

## Models on Amazon Bedrock

Write `bedrock/` in front of the model.

```bash
export AWS_BEARER_TOKEN_BEDROCK=...        # a Bedrock API key
export AWS_REGION=...
```

Claude models go by their usual names. For any other model, give its price in US dollars for a million tokens in and out, so that your limit holds:

```bash
export MODEL_EXPERIMENTS_BEDROCK_MODELS="openai.gpt-oss-120b-1:0=0.15/0.60"
```

That price is only an example. Take the real one from Amazon's price list.
