# Best-performing pipeline versions

Grouped by corpora and datasets.

Values are means per group.

## Corpora: Millennium Series

### Dataset: QA.csv

<table>
  <thead>
    <tr>
      <th rowspan="2">Rank</th>
      <th rowspan="2">Pipeline-model</th>
      <th colspan="1">Correctness</th>
      <th colspan="4">Retrieval results</th>
      <th colspan="2">Assembled context</th>
      <th colspan="2">Answer quality</th>
      <th rowspan="2">Latency (s)</th>
      <th rowspan="2">Est. cost (USD/question)</th>
      <th rowspan="2">Experiment ID</th>
      <th rowspan="2">Execution ID</th>
    </tr>
    <tr>
      <th></th>
      <th>P5</th>
      <th>P10</th>
      <th>H5</th>
      <th>H10</th>
      <th>SetP</th>
      <th>CtxR</th>
      <th>Faith</th>
      <th>Rel</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <th>1</th>
      <td>v2.51-qwen4:35b-a3b</td>
      <td>0.97(36)</td>
      <td>0.10(2)</td>
      <td>—</td>
      <td>1.00(1)</td>
      <td>—</td>
      <td>0.11(5)</td>
      <td>0.38(5)</td>
      <td>0.99(19)</td>
      <td>0.92(36)</td>
      <td>8.62</td>
      <td>0.000</td>
      <td><a href="78014038c0cd4584">7801</a></td>
      <td><a href="8e6953e4-2ad9-4c57-9858-18327998acdb">8e69</a></td>
    </tr>
    <tr>
      <th>2</th>
      <td>v2.33-qwen4:35b-a3b</td>
      <td>0.95(36)</td>
      <td>0.25(4)</td>
      <td>—</td>
      <td>—</td>
      <td>—</td>
      <td>0.12(5)</td>
      <td>0.58(5)</td>
      <td>0.99(23)</td>
      <td>0.92(36)</td>
      <td>10.22</td>
      <td>0.000</td>
      <td><a href="cb6af01e2d0cafee">cb6a</a></td>
      <td><a href="08c638b7-cd1e-43f1-9266-4e29768ab1e2">08c6</a></td>
    </tr>
    <tr>
      <th>3</th>
      <td>v2.20-gpt-6-luna</td>
      <td>0.92(36)</td>
      <td>0.49(5)</td>
      <td>0.25(1)</td>
      <td>1.00(2)</td>
      <td>1.00(1)</td>
      <td>0.24(5)</td>
      <td>0.80(5)</td>
      <td>0.90(31)</td>
      <td>0.92(36)</td>
      <td>10.39</td>
      <td>0.001</td>
      <td><a href="544025b5811a05c6">5440</a></td>
      <td><a href="bc42ea70">bc42</a></td>
    </tr>
    <tr>
      <th>4</th>
      <td>v2.12-gpt-6-luna</td>
      <td>0.91(36)</td>
      <td>0.34(28)</td>
      <td>0.12(5)</td>
      <td>0.50(2)</td>
      <td>0.75(2)</td>
      <td>0.16(30)</td>
      <td>0.61(30)</td>
      <td>0.91(36)</td>
      <td>0.89(36)</td>
      <td>23.23</td>
      <td>0.002</td>
      <td><a href="764cc2418408a4ea">764c</a></td>
      <td><a href="d5e9c5ad">d5e9</a></td>
    </tr>
    <tr>
      <th>5</th>
      <td>v2.18-gpt-6-luna</td>
      <td>0.90(35)</td>
      <td>0.37(5)</td>
      <td>0.25(1)</td>
      <td>1.00(2)</td>
      <td>—</td>
      <td>0.14(5)</td>
      <td>0.77(5)</td>
      <td>0.94(31)</td>
      <td>0.89(35)</td>
      <td>23.96</td>
      <td>0.002</td>
      <td><a href="e7a4854a33235026">e7a4</a></td>
      <td><a href="5bd718f0">5bd7</a></td>
    </tr>
  </tbody>
</table>

The v2.51-qwen4:35b-a3b and v2.33-qwen4:35b-a3b rows use `answer_correctness_v2`, with latency recorded as mean answer time and local inference shown as `$0.000/question` (no recorded provider charge). Faith and Rel were evaluated with local `qwen3:8b`. Retrieval metrics were scored from the recorded traces against collection-specific qrels v5 sidecars: v2.51 used `corpora/millennium/retrieval-qrels.v5-59b17360dd15df4153a1.json` for `millennium_books_59b17360dd15df4153a1`, and v2.33 used `corpora/millennium/retrieval-qrels.v5-6ceed065d4141e932cac.json` for `millennium_books_6ceed065d4141e932cac`. Headline retrieval metrics are direct-only; Hit@K is used for single-evidence questions; broad and `awaiting_user` qrels are skipped. 2026-12-27 evaluator coverage: v2.51 P@5 2/36, P@10 0/36, H@5 1/36, H@10 0/36, SetP 5/36, CtxR 5/36; v2.33 P@5 4/36, P@10 0/36, H@5 0/36, H@10 0/36, SetP 5/36, CtxR 5/36, Faith 23/36, Rel 36/36. P@10 is blank because recorded search lists stayed under 10 hits. QA.csv retrieval coverage is thin because 28 items are still `awaiting_user` and one item is broad. v2.33 Faith was skipped on 13 traces whose recorded agent context could not be verified.

2026-11-13 evaluator coverage for the QA.csv v2.18-gpt-6-luna row: P@5 30/36, P@10 5/36, H@5 2/36, H@10 1/36, SetP 33/36, CtxR 30/36, Faith 0/36, Rel 36/36. Faithfulness was unavailable because the recorded traces lacked sufficient agent input or used unsupported or rewritten answer paths.

2026-11-26 evaluator coverage for v2.17 OpenAI: P@5 5/36, P@10 1/36, H@5 2/36, H@10 1/36, SetP 5/36, CtxR 5/36, Faith 32/36, Rel 36/36. Retrieval metrics were available for five qrels-ready questions; faithfulness was skipped for four answers that were rewritten after the agent response.

### Dataset: set3

<table>
  <thead>
    <tr>
      <th rowspan="2">Rank</th>
      <th rowspan="2">Pipeline-model</th>
      <th colspan="1">Correctness</th>
      <th colspan="4">Retrieval results</th>
      <th colspan="2">Assembled context</th>
      <th colspan="2">Answer quality</th>
      <th rowspan="2">Latency (s)</th>
      <th rowspan="2">Est. cost (USD/question)</th>
      <th rowspan="2">Experiment ID</th>
      <th rowspan="2">Execution ID</th>
    </tr>
    <tr>
      <th></th>
      <th>P5</th>
      <th>P10</th>
      <th>H5</th>
      <th>H10</th>
      <th>SetP</th>
      <th>CtxR</th>
      <th>Faith</th>
      <th>Rel</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <th>1</th>
      <td>v2.51-qwen4:35b-a3b</td>
      <td>0.98(15)</td>
      <td>0.14(8)</td>
      <td>—</td>
      <td>—</td>
      <td>—</td>
      <td>0.05(13)</td>
      <td>0.69(13)</td>
      <td>1.00(15)</td>
      <td>1.00(15)</td>
      <td>13.38</td>
      <td>0.000</td>
      <td><a href="03f0642d0a7590ea">03f0</a></td>
      <td><a href="de3e9bde-458d-407c-9ede-aef5ba316cc0">de3e</a></td>
    </tr>
    <tr>
      <th>2</th>
      <td>v2.20-qwen4:35b-a3b</td>
      <td>0.93(15)</td>
      <td>0.07(13)</td>
      <td>0.06(3)</td>
      <td>—</td>
      <td>—</td>
      <td>0.04(13)</td>
      <td>0.85(13)</td>
      <td>0.76(13)</td>
      <td>1.00(15)</td>
      <td>44.15</td>
      <td>0.000</td>
      <td><a href="e790d30a09acb5dc">e790</a></td>
      <td><a href="189cc727-8460-46e1-af03-20e01dfe756d">189c</a></td>
    </tr>
    <tr>
      <th>3</th>
      <td>v2.16-gpt-6-luna</td>
      <td>0.90(15)</td>
      <td>0.09(13)</td>
      <td>0.07(3)</td>
      <td>—</td>
      <td>—</td>
      <td>0.04(13)</td>
      <td>0.85(13)</td>
      <td>0.97(9)</td>
      <td>0.94(15)</td>
      <td>29.97</td>
      <td>0.003</td>
      <td><a href="37ebe85de2796617">37eb</a></td>
      <td><a href="2bfa8acb">2bfa</a></td>
    </tr>
    <tr>
      <th>4</th>
      <td>v2.18-gpt-6-luna</td>
      <td>0.88(15)</td>
      <td>0.10(13)</td>
      <td>0.00(1)</td>
      <td>—</td>
      <td>—</td>
      <td>0.04(13)</td>
      <td>0.77(13)</td>
      <td>0.95(15)</td>
      <td>0.97(15)</td>
      <td>31.36</td>
      <td>0.004</td>
      <td><a href="341887bb49c414d9">3418</a></td>
      <td><a href="24a6e548">24a6</a></td>
    </tr>
    <tr>
      <th>5</th>
      <td>v2.20-gpt-6-luna</td>
      <td>0.84(15)</td>
      <td>0.08(13)</td>
      <td>0.00(1)</td>
      <td>—</td>
      <td>—</td>
      <td>0.05(13)</td>
      <td>0.62(13)</td>
      <td>0.99(15)</td>
      <td>0.87(15)</td>
      <td>11.88</td>
      <td>0.001</td>
      <td><a href="b96a0a2f3c6cc29d">b96a</a></td>
      <td><a href="f20a2184">f20a</a></td>
    </tr>
  </tbody>
</table>

The v2.51-qwen4:35b-a3b row uses `answer_correctness_v2` and local `qwen3:8b` Faith/Rel. Retrieval metrics were scored from the recorded traces against sidecar `corpora/millennium/retrieval-qrels.v5-59b17360dd15df4153a1.json` for collection `millennium_books_59b17360dd15df4153a1`. Headline retrieval metrics are direct-only; broad qrels are skipped. 2026-12-27 evaluator coverage: P@5 8/15, P@10 0/15, SetP 13/15, CtxR 13/15. P@10 is blank because recorded search lists stayed under 10 hits. Hit@K was unavailable because no items had single-evidence qrels. Local inference has no recorded provider charge (`$0.000/question`).

### Dataset: right-set-3

<table>
  <thead>
    <tr>
      <th rowspan="2">Rank</th>
      <th rowspan="2">Pipeline-model</th>
      <th colspan="1">Correctness</th>
      <th colspan="4">Retrieval results</th>
      <th colspan="2">Assembled context</th>
      <th colspan="2">Answer quality</th>
      <th rowspan="2">Latency (s)</th>
      <th rowspan="2">Est. cost (USD/question)</th>
      <th rowspan="2">Experiment ID</th>
      <th rowspan="2">Execution ID</th>
    </tr>
    <tr>
      <th></th>
      <th>P5</th>
      <th>P10</th>
      <th>H5</th>
      <th>H10</th>
      <th>SetP</th>
      <th>CtxR</th>
      <th>Faith</th>
      <th>Rel</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <th>1</th>
      <td>v2.20-qwen4:35b-a3b</td>
      <td>0.97(28)</td>
      <td>0.09(21)</td>
      <td>0.11(6)</td>
      <td>—</td>
      <td>—</td>
      <td>0.04(24)</td>
      <td>0.63(23)</td>
      <td>0.85(23)</td>
      <td>1.00(28)</td>
      <td>41.62</td>
      <td>0.000</td>
      <td><a href="1425910c03f324f3">1425</a></td>
      <td><a href="68ba4fdd-89b3-49bd-9db5-64245f2fae9a">68ba</a></td>
    </tr>
    <tr>
      <th>2</th>
      <td>v2.51-qwen4:35b-a3b</td>
      <td>0.94(28)</td>
      <td>0.13(13)</td>
      <td>—</td>
      <td>—</td>
      <td>—</td>
      <td>0.06(24)</td>
      <td>0.61(23)</td>
      <td>1.00(23)</td>
      <td>1.00(28)</td>
      <td>12.07</td>
      <td>0.000</td>
      <td><a href="91721541480eb8ce">9172</a></td>
      <td><a href="65a15231-f07d-41a6-805d-cc2a0cb099b5">65a1</a></td>
    </tr>
    <tr>
      <th>3</th>
      <td>v2.18-qwen3.6:35b</td>
      <td>0.94(28)</td>
      <td>0.10(20)</td>
      <td>0.09(7)</td>
      <td>—</td>
      <td>—</td>
      <td>0.03(24)</td>
      <td>0.54(23)</td>
      <td>0.81(21)</td>
      <td>0.97(28)</td>
      <td>56.78</td>
      <td>0.000</td>
      <td><a href="b5ac817313a68399">b5ac</a></td>
      <td><a href="754174c1">7541</a></td>
    </tr>
    <tr>
      <th>4</th>
      <td>v2.33-qwen4:35b-a3b</td>
      <td>0.93(28)</td>
      <td>0.08(17)</td>
      <td>—</td>
      <td>—</td>
      <td>—</td>
      <td>0.05(24)</td>
      <td>0.59(23)</td>
      <td>1.00(26)</td>
      <td>0.96(28)</td>
      <td>14.75</td>
      <td>0.000</td>
      <td><a href="2d1cfe33471cd974">2d1c</a></td>
      <td><a href="ea436f77-bf3f-434a-9f5a-ff397f539b35">ea43</a></td>
    </tr>
    <tr>
      <th>5</th>
      <td>v2.13-qwen3.6:35b</td>
      <td>0.91(28)</td>
      <td>0.09(18)</td>
      <td>0.08(4)</td>
      <td>—</td>
      <td>—</td>
      <td>0.02(24)</td>
      <td>0.48(23)</td>
      <td>0.92(17)</td>
      <td>0.98(28)</td>
      <td>47.71</td>
      <td>N/A</td>
      <td><a href="99b35b171b966af9">99b3</a></td>
      <td><a href="3d8897b7">3d88</a></td>
    </tr>
  </tbody>
</table>

2026-11-13 evaluator coverage for the previous v2.13-qwen3.6:35b winner: P@5 18/28, P@10 4/28, SetP 24/28, CtxR 23/28, Faith 17/28, Rel 28/28. Faithfulness was unavailable on 11 traces because of answer-path or rewrite guards.

2026-11-30 evaluator coverage for the v2.18-qwen3.6:35b winner: P@5 20/28, P@10 7/28, SetP 24/28, CtxR 23/28, Faith 21/28, Rel 28/28. Hit@K was unavailable because no items had single-evidence qrels.

2026-12-27 retrieval scoring for v2.51-qwen4:35b-a3b used sidecar `corpora/millennium/retrieval-qrels.v5-59b17360dd15df4153a1.json` for collection `millennium_books_59b17360dd15df4153a1`. Coverage: P@5 13/28, P@10 0/28, SetP 24/28, CtxR 23/28. Existing Faith 1.00(23) and Rel 1.00(28) were left unchanged. For v2.33-qwen4:35b-a3b, retrieval used sidecar `corpora/millennium/retrieval-qrels.v5-6ceed065d4141e932cac.json` for collection `millennium_books_6ceed065d4141e932cac`, and Faith/Rel were judged with local `qwen3:8b`. Coverage: P@5 17/28, P@10 0/28, SetP 24/28, CtxR 23/28, Faith 26/28, Rel 28/28. Headline retrieval metrics are direct-only; broad qrels are skipped. P@10 is blank because recorded search lists stayed under 10 hits. Hit@K was unavailable because no items had single-evidence qrels. v2.33 Faith was skipped on 2 traces whose recorded agent context could not be verified.

### Dataset: Additional Questions

<table>
  <thead>
    <tr>
      <th rowspan="2">Rank</th>
      <th rowspan="2">Pipeline-model</th>
      <th colspan="1">Correctness</th>
      <th colspan="4">Retrieval results</th>
      <th colspan="2">Assembled context</th>
      <th colspan="2">Answer quality</th>
      <th rowspan="2">Latency (s)</th>
      <th rowspan="2">Est. cost (USD/question)</th>
      <th rowspan="2">Experiment ID</th>
      <th rowspan="2">Execution ID</th>
    </tr>
    <tr>
      <th></th>
      <th>P5</th>
      <th>P10</th>
      <th>H5</th>
      <th>H10</th>
      <th>SetP</th>
      <th>CtxR</th>
      <th>Faith</th>
      <th>Rel</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <th>1</th>
      <td>v2.16-gpt-6-luna</td>
      <td>1.00(9)</td>
      <td>0.09(6)</td>
      <td>0.10(1)</td>
      <td>—</td>
      <td>—</td>
      <td>0.06(9)</td>
      <td>0.94(9)</td>
      <td>0.92(6)</td>
      <td>1.00(9)</td>
      <td>28.71</td>
      <td>0.003</td>
      <td><a href="4411d1a1728f4990">4411</a></td>
      <td><a href="4bcb3bce">4bcb</a></td>
    </tr>
    <tr>
      <th>2</th>
      <td>v2.12-qwen3.6:35b</td>
      <td>0.99(8)</td>
      <td>0.08(4)</td>
      <td>0.03(2)</td>
      <td>—</td>
      <td>—</td>
      <td>0.04(8)</td>
      <td>0.69(8)</td>
      <td>0.74(6)</td>
      <td>0.94(8)</td>
      <td>54.50</td>
      <td>N/A</td>
      <td><a href="b2e7fb1676745447">b2e7</a></td>
      <td><a href="090606b4">0906</a></td>
    </tr>
    <tr>
      <th>3</th>
      <td>v2.2-qwen3:8b</td>
      <td>0.98(8)</td>
      <td>0.10(6)</td>
      <td>—</td>
      <td>—</td>
      <td>—</td>
      <td>0.04(8)</td>
      <td>0.81(8)</td>
      <td>—</td>
      <td>1.00(8)</td>
      <td>36.06</td>
      <td>—</td>
      <td><a href="4a467771e91507c9">4a46</a></td>
      <td><a href="a684db5d">a684</a></td>
    </tr>
    <tr>
      <th>4</th>
      <td>v2.3-gpt-6-luna</td>
      <td>0.95(8)</td>
      <td>0.13(4)</td>
      <td>0.05(2)</td>
      <td>—</td>
      <td>—</td>
      <td>0.30(8)</td>
      <td>0.88(8)</td>
      <td>1.00(6)</td>
      <td>0.91(8)</td>
      <td>11.09</td>
      <td>0.001</td>
      <td><a href="49f6f90f2223667a">49f6</a></td>
      <td><a href="6494f50f">6494</a></td>
    </tr>
    <tr>
      <th>5</th>
      <td>v2.51-qwen4:35b-a3b</td>
      <td>0.93(11)</td>
      <td>0.13(7)</td>
      <td>—</td>
      <td>—</td>
      <td>—</td>
      <td>0.05(9)</td>
      <td>0.78(9)</td>
      <td>1.00(10)</td>
      <td>1.00(11)</td>
      <td>12.59</td>
      <td>0.000</td>
      <td><a href="9359107be61f3ea1">9359</a></td>
      <td><a href="e2c37aee-4a1e-4361-a30b-64658ce19068">e2c3</a></td>
    </tr>
  </tbody>
</table>

The v2.51-qwen4:35b-a3b row is a sequential local Ollama run using `answer_correctness_v2`, with Faith and Rel evaluated by local `qwen3:8b`. Retrieval metrics were scored from the recorded traces against sidecar `corpora/millennium/retrieval-qrels.v5-59b17360dd15df4153a1.json` for collection `millennium_books_59b17360dd15df4153a1`. Headline retrieval metrics are direct-only. 2026-12-27 evaluator coverage: P@5 7/11, P@10 0/11, SetP 9/11, CtxR 9/11. Two items had no qrels and were skipped. P@10 is blank because recorded search lists stayed under 10 hits. Hit@K was unavailable because no items had single-evidence qrels. Local inference has no recorded provider charge, shown as `$0.000/question`.

Quality-metric counts vary because qrels or trace paths do not support every measure.

## Corpora: The Alienist

### Dataset: set-1

<table>
  <thead>
    <tr>
      <th rowspan="2">Rank</th>
      <th rowspan="2">Pipeline-model</th>
      <th colspan="1">Correctness</th>
      <th colspan="4">Retrieval results</th>
      <th colspan="2">Assembled context</th>
      <th colspan="2">Answer quality</th>
      <th rowspan="2">Latency (s)</th>
      <th rowspan="2">Est. cost (USD/question)</th>
      <th rowspan="2">Experiment ID</th>
      <th rowspan="2">Execution ID</th>
    </tr>
    <tr>
      <th></th>
      <th>P5</th>
      <th>P10</th>
      <th>H5</th>
      <th>H10</th>
      <th>SetP</th>
      <th>CtxR</th>
      <th>Faith</th>
      <th>Rel</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <th>1</th>
      <td>v2.51-qwen4:35b-a3b</td>
      <td>0.86(14)</td>
      <td>0.10(11)</td>
      <td>—</td>
      <td>—</td>
      <td>—</td>
      <td>0.08(14)</td>
      <td>0.55(14)</td>
      <td>1.00(13)</td>
      <td>1.00(14)</td>
      <td>12.46</td>
      <td>0.000</td>
      <td><a href="73137409e30f9501">7313</a></td>
      <td><a href="107242ef-8fcd-4ca0-8ca3-e916c3fbeafe">1072</a></td>
    </tr>
    <tr>
      <th>2</th>
      <td>v2.12-gpt-6-luna</td>
      <td>0.82(14)</td>
      <td>0.09(13)</td>
      <td>0.08(5)</td>
      <td>—</td>
      <td>—</td>
      <td>0.04(14)</td>
      <td>0.49(14)</td>
      <td>0.95(7)</td>
      <td>0.91(14)</td>
      <td>33.67</td>
      <td>0.003</td>
      <td><a href="edfdc512a36c8a81">edfd</a></td>
      <td><a href="f5eddd27">f5ed</a></td>
    </tr>
    <tr>
      <th>3</th>
      <td>v2.12-qwen3.6:35b</td>
      <td>0.81(13)</td>
      <td>0.10(14)</td>
      <td>0.05(5)</td>
      <td>—</td>
      <td>—</td>
      <td>0.05(14)</td>
      <td>0.53(14)</td>
      <td>0.88(5)</td>
      <td>1.00(8)</td>
      <td>131.52</td>
      <td>N/A</td>
      <td><a href="8cf247970106ba60">8cf2</a></td>
      <td><a href="43d7cdf4">43d7</a></td>
    </tr>
    <tr>
      <th>4</th>
      <td>v2.16-gpt-6-luna</td>
      <td>0.64(14)</td>
      <td>0.10(12)</td>
      <td>0.04(4)</td>
      <td>—</td>
      <td>—</td>
      <td>0.05(14)</td>
      <td>0.52(14)</td>
      <td>0.84(14)</td>
      <td>0.99(14)</td>
      <td>35.99</td>
      <td>0.003</td>
      <td><a href="0f71d5a9a184ffbf">0f71</a> + <a href="2b9a46f6f6f76077">2b9a</a></td>
      <td><a href="b34a7191">b34a</a> + <a href="4afdd853">4afd</a></td>
    </tr>
  </tbody>
</table>

The v2.51-qwen4:35b-a3b row is the 2026-12-26 local Ollama set-1 run on Alienist teacher indexes. Correctness is `answer_correctness_v2` over all 14 items. Latency is mean answer time. Local inference has no recorded provider charge (`$0.000/question`). Retrieval metrics were scored from the recorded traces against sidecar `corpora/thealienist/retrieval-qrels.v2-036190559990bc1ffe47.json` for collection `thealienist_books_036190559990bc1ffe47`. The original qrels v2 file still names `thealienist_books_b579fad4de89e8892f26`; unique quote remap kept all 70 gold passage IDs unchanged on the run collection. Faith and Rel were judged with local `qwen3:8b`. Headline retrieval metrics are direct-only. 2026-12-27 evaluator coverage: P@5 11/14, P@10 0/14, SetP 14/14, CtxR 14/14, Faith 13/14, Rel 14/14. P@10 is blank because recorded search lists stayed under 10 hits. Hit@K was unavailable because no items had single-evidence qrels. Faith was skipped on 1 trace whose recorded agent context could not be verified.


### Metric abbreviations

- **P5 / P10 (Precision@5 / Precision@10)**: The proportion of relevant passages among the top 5 / 10 retrieved results (signal-to-noise ratio).
- **H5 / H10 (Hit@5 / Hit@10)**: Whether at least one relevant passage appears in the top 5 / 10 retrieved results (1 for a hit, 0 otherwise).
- **Recall@K**: The proportion of all relevant passages that appear within the top K retrieved results. This is a retrieval diagnostic; it is not one of the table columns.
- **SetP (Context Precision / Set Precision)**: The proportion of retrieved passages in the deduplicated set that are relevant to the query (signal-to-noise ratio).
- **CtxR (Context Recall)**: Whether retrieval surfaced all the necessary information or ground-truth passages required to answer the question; measured here as the share of direct gold passages found in the retrieved set.
- **Faith (Faithfulness)**: The share of answer claims supported by the retrieved evidence.
- **Rel (Relevancy)**: The judge score for whether the answer addresses the question, regardless of factual correctness.
- **Latency (s)**: Mean per-question query-and-answer time in seconds.
- **Est. cost (USD/question)**: Recorded query-agent inference cost divided by the number of questions with recorded usage.
