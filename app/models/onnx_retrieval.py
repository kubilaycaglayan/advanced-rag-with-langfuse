"""Experimental CPU INT8 retrieval. Loaded only by the opt-in runtime."""

from pathlib import Path
from tempfile import TemporaryDirectory
import warnings

from huggingface_hub import snapshot_download
import onnx
from onnx import TensorProto, helper, numpy_helper
import onnxruntime as ort
from onnxruntime.quantization import QuantType, quantize_dynamic
from sentence_transformers import CrossEncoder, SentenceTransformer
import torch
from transformers.modeling_outputs import SequenceClassifierOutput

# Rounding drift compounds through attention. The rank gate requires retaining
# the first two BERT layers on the same dynamic INT8 kernels as the control.
_TORCH_LAYERS = 2


def load_int8(model_cls, name: str, revision: str | None):
    """Preserve the pinned tokenizer, pooling, batch ordering and activation."""
    snapshot = Path(snapshot_download(name, revision=revision, local_files_only=True))
    source = snapshot / "onnx/model.onnx"
    if not source.is_file():
        raise FileNotFoundError(f"ONNX retrieval requires a local onnx/model.onnx for {name}@{revision}")

    options = ort.SessionOptions()
    options.intra_op_num_threads = 16 if model_cls is CrossEncoder else 8
    options.add_session_config_entry("session.intra_op.spin_duration_us", "500")
    with TemporaryDirectory(prefix="retrieval-int8-") as directory:
        target = Path(directory) / "model.onnx"
        if model_cls is CrossEncoder:
            ranker = CrossEncoder(str(snapshot), device="cpu", local_files_only=True)
            quantize_dynamic(source, target, weight_type=QuantType.QInt8,
                             op_types_to_quantize=["MatMul", "Gemm"])
            ranker.model = _HybridClassifier(ranker.model, source, target, options)
            return ranker

        # ORT holds the graph in memory after loading. Never write to the snapshot.
        for path in snapshot.iterdir():
            if path.name != "onnx" and path.suffix != ".onnx":
                (target.parent / path.name).symlink_to(path.absolute())
        quantize_dynamic(source, target, weight_type=QuantType.QInt8, per_channel=True)
        return SentenceTransformer(directory, device="cpu", backend="onnx", local_files_only=True,
                                   model_kwargs={"provider": "CPUExecutionProvider", "session_options": options,
                                                 "export": False, "file_name": target.name})


def _match_weights(model, source):
    """Use PyTorch's symmetric weight scale and rounding for the ONNX linear layers."""
    weights = {t.name: t for t in onnx.load(source).graph.initializer}
    initializers = {t.name: t for t in model.graph.initializer}
    for name, value in initializers.items():
        if not name.endswith("_quantized"):
            continue
        base = name.removesuffix("_quantized")
        # ORT transposes the weights when decomposing Gemm into MatMul and Add.
        array = numpy_helper.to_array(weights[base.removesuffix("_Transposed")])
        if base.endswith("_Transposed"):
            array = array.T
        tensor = torch.from_numpy(array.copy())
        observer = torch.ao.quantization.default_dynamic_qconfig.weight()
        observer(tensor)
        step, zero = observer.calculate_qparams()
        quantized = torch.quantize_per_tensor(tensor, step, zero, torch.qint8)
        value.CopyFrom(numpy_helper.from_array(quantized.int_repr().numpy(), name))
        scale = base + "_scale"
        initializers[scale].CopyFrom(numpy_helper.from_array(step.numpy().reshape(()), scale))


def _match_activations(model):
    """Match the 0–127 activation range of PyTorch dynamic Linear on x86."""
    for name, value in [("range_zero", 0.0), ("range_max", 127.0), ("min_scale", 1e-12)]:
        model.graph.initializer.append(helper.make_tensor(name, TensorProto.FLOAT, [], [value]))
    nodes = []

    def op(kind, inputs, output, **attrs):
        nodes.append(helper.make_node(kind, inputs, [output], **attrs))
        return output

    for node in model.graph.node:
        if node.op_type != "DynamicQuantizeLinear":
            nodes.append(node)
            continue
        q, scale, zero = node.output
        lower = op("ReduceMin", node.input, q + "_min", keepdims=0)
        upper = op("ReduceMax", node.input, q + "_max", keepdims=0)
        lo = op("Min", [lower, "range_zero"], q + "_lo")
        hi = op("Max", [upper, "range_zero"], q + "_hi")
        width = op("Sub", [hi, lo], q + "_width")
        step = op("Div", [width, "range_max"], q + "_step")
        op("Max", [step, "min_scale"], scale)
        bias = op("Div", [op("Neg", [lo], q + "_neg"), scale], q + "_bias")
        op("Cast", [op("Round", [bias], q + "_round")], zero, to=TensorProto.UINT8)
        op("QuantizeLinear", [node.input[0], scale, zero], q)
    del model.graph.node[:]
    model.graph.node.extend(nodes)


def _classifier_tail(target, hidden_size):
    """Extract the BERT suffix with its two inputs, hidden states and additive mask."""
    model = onnx.load(target)
    prefix = f"/encoder/layer.{_TORCH_LAYERS}/"
    layer = [node for node in model.graph.node if prefix in node.name]
    inputs = {arg for node in layer for arg in node.input if arg.startswith("/") and "/encoder/" not in arg}
    hidden = next((n.input[0] for n in layer if n.name.endswith("/attention/self/Shape")), None)
    if not hidden or len(inputs) != 1:
        raise ValueError("ONNX reranking requires the BERT encoder layout with a shared attention mask")
    mask = inputs.pop()
    for name, dims in [(hidden, ["batch", "sequence", hidden_size]), (mask, ["batch", 1, 1, "sequence"])]:
        model.graph.value_info.append(helper.make_tensor_value_info(name, TensorProto.FLOAT, dims))
    return onnx.utils.Extractor(model).extract_model([hidden, mask], ["logits"])


class _HybridClassifier(torch.nn.Module):
    def __init__(self, classifier, source, target, options):
        super().__init__()
        self.config = classifier.config
        self.device = torch.device("cpu")
        tail = _classifier_tail(target, self.config.hidden_size)
        _match_weights(tail, source)
        _match_activations(tail)
        self.session = ort.InferenceSession(tail.SerializeToString(), sess_options=options,
                                            providers=["CPUExecutionProvider"])
        self.hidden, self.mask = (x.name for x in self.session.get_inputs())
        encoder = classifier.bert
        encoder.encoder.layer = encoder.encoder.layer[:_TORCH_LAYERS]
        encoder.pooler = None
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            self.encoder = torch.ao.quantization.quantize_dynamic(encoder, {torch.nn.Linear}, dtype=torch.qint8)

    def forward(self, **features):
        hidden = self.encoder(**features).last_hidden_state
        mask = (1 - features["attention_mask"][:, None, None, :].float()) * torch.finfo(torch.float32).min
        logits, = self.session.run(["logits"], {self.hidden: hidden.numpy(), self.mask: mask.numpy()})
        return SequenceClassifierOutput(logits=torch.from_numpy(logits))
