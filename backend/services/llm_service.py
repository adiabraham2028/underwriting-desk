from services.local_runtime import runtime


class TruncatedResponseError(Exception):
    pass


class LLMService:
    provider = "local"
    model = "qwen3.5-4b-q4km" if runtime.installed else "local-gguf-unavailable"

    async def complete(self, system_prompt, user_content, max_tokens=4096, **_):
        return await runtime.generate(system_prompt, user_content, max_tokens)

    async def complete_json(
        self, system_prompt, user_content, max_tokens=4096, *, schema=None, **_
    ):
        return await runtime.generate(
            system_prompt, user_content, max_tokens, as_json=True, schema=schema
        )

    async def complete_with_retry(self, system_prompt, user_content, max_tokens=2048, **_):
        return await self.complete(system_prompt, user_content, max_tokens)

    async def complete_json_with_retry(
        self, system_prompt, user_content, max_tokens=2048, **kwargs
    ):
        return await self.complete_json(system_prompt, user_content, max_tokens, **kwargs)


llm = LLMService()
