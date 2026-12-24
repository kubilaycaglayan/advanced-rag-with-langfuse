const byId = (id) => document.getElementById(id)
const form = byId("chat-form")
const question = byId("question")
const picker = byId("model-picker")
const pickerStatus = byId("model-picker-status")
const askButton = byId("ask-button")
const chatStatus = byId("chat-status")
const results = byId("results")
const pipelineLabel = byId("pipeline-label")

let models = []

function text(value) {
  return document.createTextNode(value == null ? "" : String(value))
}

function formatSeconds(value) {
  return typeof value === "number" && Number.isFinite(value) ? `${value.toFixed(2)}s` : "—"
}

function metadata(result) {
  const items = [["Latency", formatSeconds(result?.latency_seconds)], ["Tool calls", result?.tool_calls ?? "—"],
    ["Trace", result?.trace_id || "Not recorded"]]
  const list = document.createElement("dl")
  list.className = "model-metadata"
  for (const [label, value] of items) {
    const term = document.createElement("dt")
    term.append(text(label))
    const detail = document.createElement("dd")
    detail.append(text(value))
    list.append(term, detail)
  }
  return list
}

function card(model) {
  const article = document.createElement("article")
  article.className = "model-card"
  article.dataset.modelId = model.id
  const heading = document.createElement("div")
  heading.className = "model-card-heading"
  const title = document.createElement("h2")
  title.append(text(model.label))
  const tag = document.createElement("code")
  tag.setAttribute("translate", "no")
  tag.append(text(model.model))
  heading.append(title, tag)
  const status = document.createElement("p")
  status.className = "model-status"
  status.setAttribute("role", "status")
  const answer = document.createElement("div")
  answer.className = "model-answer"
  answer.setAttribute("aria-live", "polite")
  answer.append(text("Waiting for a question."))
  const details = document.createElement("div")
  details.className = "model-details"
  article.append(heading, status, answer, details)
  return { article, status, answer, details }
}

function selectedModels() {
  return models.filter((model) => picker.querySelector(`input[value="${CSS.escape(model.id)}"]`)?.checked)
}

function renderPicker() {
  picker.replaceChildren()
  const legend = document.createElement("legend")
  legend.append(text("Models"))
  picker.append(legend)
  for (const model of models) {
    const label = document.createElement("label")
    label.className = "model-option"
    const input = document.createElement("input")
    input.type = "checkbox"
    input.name = "models"
    input.value = model.id
    input.checked = true
    const name = document.createElement("span")
    name.append(text(model.label))
    const tag = document.createElement("code")
    tag.setAttribute("translate", "no")
    tag.append(text(model.model))
    label.append(input, name, tag)
    picker.append(label)
  }
  askButton.disabled = selectedModels().length === 0
  picker.addEventListener("change", () => { askButton.disabled = selectedModels().length === 0 })
}

async function readModel(model, output, comparisonId) {
  output.status.textContent = "Starting…"
  output.answer.replaceChildren()
  let streamed = ""
  try {
    const response = await fetch("/api/model-chat", {
      method: "POST",
      headers: { "Content-Type": "application/json", "Accept": "application/x-ndjson" },
      body: JSON.stringify({ question: question.value.trim(), model_id: model.id, comparison_id: comparisonId }),
    })
    if (!response.ok) {
      let message = "The model could not answer this question."
      try { message = (await response.json()).error || message } catch {}
      throw new Error(message)
    }
    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ""
    while (true) {
      const { value, done } = await reader.read()
      buffer += decoder.decode(value || new Uint8Array(), { stream: !done })
      const lines = buffer.split("\n")
      buffer = lines.pop()
      for (const line of lines) {
        if (!line.trim()) continue
        const event = JSON.parse(line)
        if (event.type === "status") output.status.textContent = `${event.status}…`
        if (event.type === "token") {
          streamed += event.text || ""
          output.answer.textContent = streamed
        }
        if (event.type === "error") throw new Error(event.detail || event.error || "The model could not answer this question.")
        if (event.type === "done") {
          const result = event.result || {}
          output.answer.textContent = result.answer || streamed || "No answer returned."
          output.status.textContent = "Complete"
          output.details.replaceChildren(metadata(result))
          if (result.citations?.length) {
            const citationDetails = document.createElement("details")
            const summary = document.createElement("summary")
            summary.append(text(`Citations (${result.citations.length})`))
            const citationText = document.createElement("p")
            citationText.append(text(result.citations.join(" ")))
            citationDetails.append(summary, citationText)
            output.details.append(citationDetails)
          }
          if (result.evidence) {
            const evidenceDetails = document.createElement("details")
            const summary = document.createElement("summary")
            summary.append(text("Retrieved evidence"))
            const evidenceText = document.createElement("pre")
            evidenceText.append(text(result.evidence))
            evidenceDetails.append(summary, evidenceText)
            output.details.append(evidenceDetails)
          }
        }
      }
      if (done) break
    }
  } catch (error) {
    output.status.textContent = "Failed"
    output.answer.classList.add("error")
    output.answer.textContent = error.message || "The model could not answer this question."
  }
}

question.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || !event.metaKey || event.isComposing) return
  event.preventDefault()
  if (!event.repeat && !askButton.disabled) form.requestSubmit(askButton)
})

form.addEventListener("submit", async (event) => {
  event.preventDefault()
  const selected = selectedModels()
  if (!question.value.trim() || !selected.length) return
  askButton.disabled = true
  results.replaceChildren()
  results.hidden = false
  chatStatus.textContent = `Running ${selected.length} model${selected.length === 1 ? "" : "s"}…`
  const comparisonId = crypto.randomUUID()
  const outputs = selected.map((model) => {
    const output = card(model)
    results.append(output.article)
    return { model, output }
  })
  await Promise.all(outputs.map(({ model, output }) => readModel(model, output, comparisonId)))
  chatStatus.textContent = "Comparison complete."
  askButton.disabled = selectedModels().length === 0
})

fetch("/api/model-chat/config")
  .then((response) => {
    if (!response.ok) throw new Error("Could not load model configuration.")
    return response.json()
  })
  .then((config) => {
    models = Array.isArray(config.models) ? config.models : []
    pipelineLabel.textContent = config.pipeline ? `Pipeline ${config.pipeline}` : ""
    if (!models.length) throw new Error("No models are configured.")
    renderPicker()
  })
  .catch((error) => {
    picker.replaceChildren()
    pickerStatus.textContent = error.message
    pickerStatus.className = "error"
    askButton.disabled = true
  })
