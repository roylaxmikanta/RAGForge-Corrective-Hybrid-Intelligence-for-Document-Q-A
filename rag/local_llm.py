"""Optional self-hosted inference, using only local weights and compute."""
from threading import Lock
from types import SimpleNamespace


class LocalModel:
    def __init__(self, model_id):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self.tokenizer = AutoTokenizer.from_pretrained(model_id)
        self.tokenizer.truncation_side = "left"
        self.model = AutoModelForCausalLM.from_pretrained(model_id, dtype=torch.float32).eval()
        self.lock = Lock()

    def generate(self, messages):
        import torch

        roles = {"human": "user", "ai": "assistant"}
        turns = [{"role": roles.get(role, role), "content": text} for role, text in messages]
        with torch.inference_mode():
            prompt = self.tokenizer.apply_chat_template(turns, tokenize=False, add_generation_prompt=True)
            inputs = self.tokenizer(prompt, return_tensors="pt", truncation=True, max_length=8192).to(self.model.device)
            output = self.model.generate(**inputs, max_new_tokens=384, do_sample=False,
                                         repetition_penalty=1.08, pad_token_id=self.tokenizer.eos_token_id)
            answer = self.tokenizer.decode(output[0, inputs.input_ids.shape[-1]:], skip_special_tokens=True)
        return answer.strip()

    def invoke(self, messages):
        with self.lock:
            return SimpleNamespace(content=self.generate(messages))

    def stream(self, messages):
        response = self.invoke(messages).content
        for i in range(0, len(response), 12):
            yield SimpleNamespace(content=response[i:i + 12])
