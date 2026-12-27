import asyncio
import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.api.questions import ask_stream
from app.api.schemas import AskRequest
from app.answering.streaming import current_answer_stream


class StreamingApiTests(unittest.TestCase):
    def test_first_token_is_delivered_before_pipeline_finishes(self):
        release = threading.Event()
        finished = threading.Event()
        result = {"answer": "Hello world", "citations": [], "trace_id": "t" * 32,
                  "pipeline_id": "pipeline-test"}

        def run(request, prepared, *, on_trace=None, on_token=None, on_status=None):
            stream = current_answer_stream()
            if stream is None:
                raise AssertionError("stream session missing")
            stream.token("Hello ")
            if not release.wait(5):
                raise RuntimeError("test did not release the pipeline")
            stream.token("world")
            stream.finish(result["answer"])
            finished.set()
            return result

        slot = SimpleNamespace(close=lambda: None)
        with patch("app.api.questions._prepare_ask", return_value={}), \
             patch("app.api.questions._reserve_ask_slot", return_value=slot), \
             patch("app.api.questions._run_ask", side_effect=run):
            response = ask_stream(AskRequest(question="Who?"))

            async def read_events():
                iterator = response.body_iterator.__aiter__()
                first = json.loads(await iterator.__anext__())
                self.assertFalse(finished.is_set(), "pipeline finished before the first token was read")
                release.set()
                remaining = [json.loads(event) async for event in iterator]
                return first, remaining

            first, remaining = asyncio.run(asyncio.wait_for(read_events(), timeout=5))

        self.assertEqual(first, {"type": "token", "text": "Hello "})
        self.assertTrue(finished.is_set())
        self.assertEqual(remaining[-1]["type"], "done")
        self.assertEqual(remaining[-1]["result"], result)
        streamed = first["text"] + "".join(event.get("text", "") for event in remaining
                                           if event["type"] == "token")
        self.assertEqual(streamed, result["answer"])


if __name__ == "__main__":
    unittest.main()
