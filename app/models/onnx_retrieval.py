"""CPU-only INT8 retrieval from pinned local ONNX graphs."""

from pathlib import Path
from tempfile import TemporaryDirectory


def load_int8(model_cls, name: str, revision: str | None):
    """Let Sentence Transformers handle tokenization, pooling and score activation."""
    try:
        import onnxruntime as ort
        from onnxruntime.quantization import QuantType, quantize_dynamic
        from huggingface_hub import snapshot_download
    except ImportError as exc:
        raise RuntimeError("ONNX retrieval requires the app image built with INSTALL_ONNX=true") from exc

    snapshot = Path(snapshot_download(name, revision=revision, local_files_only=True))
    source = snapshot / "onnx/model.onnx"
    if not source.is_file():
        raise FileNotFoundError(f"ONNX retrieval requires a local onnx/model.onnx for {name}@{revision}")

    # Keep the pinned snapshot read-only. ORT holds the graph in memory after loading.
    with TemporaryDirectory(prefix="retrieval-int8-") as directory:
        root = Path(directory)
        for path in snapshot.iterdir():
            if path.name != "onnx" and path.suffix != ".onnx":
                (root / path.name).symlink_to(path.absolute())
        quantize_dynamic(source, root / "model.onnx", weight_type=QuantType.QInt8, per_channel=True)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 8
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        return model_cls(directory, device="cpu", backend="onnx", local_files_only=True,
                         model_kwargs={"provider": "CPUExecutionProvider", "session_options": options,
                                       "export": False, "file_name": "model.onnx"})
