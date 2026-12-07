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
      <th>Qwen</th>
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
      <th>2</th>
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
      <th>3</th>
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
    <tr>
      <th>4</th>
      <td>v2.16-gpt-6-luna</td>
      <td>0.90(36)</td>
      <td>0.29(31)</td>
      <td>0.15(3)</td>
      <td>1.00(2)</td>
      <td>—</td>
      <td>0.14(33)</td>
      <td>0.64(30)</td>
      <td>0.98(24)</td>
      <td>0.91(36)</td>
      <td>22.40</td>
      <td>0.002</td>
      <td><a href="4dc5a0a71e072c74">4dc5</a></td>
      <td><a href="2a7000ac">2a70</a></td>
    </tr>
    <tr>
      <th>5</th>
      <td>v2.20-qwen4:35b-a3b</td>
      <td>0.89(36)</td>
      <td>0.20(5)</td>
      <td>0.12(3)</td>
      <td>1.00(2)</td>
      <td>1.00(2)</td>
      <td>0.08(5)</td>
      <td>0.76(5)</td>
      <td>0.92(29)</td>
      <td>0.93(36)</td>
      <td>33.28</td>
      <td>0.000</td>
      <td><a href="c84bd5d6b5bf20ec">c84b</a></td>
      <td><a href="012f4325-491d-4883-bb5d-61a46ee200eb">012f</a></td>
    </tr>
    <tr>
      <th>6</th>
      <td>v2.1-qwen3:8b</td>
      <td>0.88(36)</td>
      <td>0.18(30)</td>
      <td>0.16(5)</td>
      <td>0.75(2)</td>
      <td>0.50(1)</td>
      <td>0.10(33)</td>
      <td>0.49(30)</td>
      <td>—</td>
      <td>0.85(36)</td>
      <td>31.01</td>
      <td>—</td>
      <td><a href="40346a8d399ed2c7">4034</a></td>
      <td><a href="1693c551">1693</a></td>
    </tr>
  </tbody>
</table>

2026-11-13 evaluator coverage for QA.csv rank 3: P@5 30/36, P@10 5/36, H@5 2/36, H@10 1/36, SetP 33/36, CtxR 30/36, Faith 0/36, Rel 36/36. Faithfulness was unavailable because the recorded traces lacked sufficient agent input or used unsupported or rewritten answer paths.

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
      <th>Qwen</th>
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
      <th>2</th>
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
      <th>3</th>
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
      <th>4</th>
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
    <tr>
      <th>5</th>
      <td>v2.18-qwen3.6:35b</td>
      <td>0.82(15)</td>
      <td>0.03(8)</td>
      <td>0.00(1)</td>
      <td>—</td>
      <td>—</td>
      <td>0.02(13)</td>
      <td>0.42(13)</td>
      <td>0.74(11)</td>
      <td>0.96(15)</td>
      <td>62.08</td>
      <td>0.000</td>
      <td><a href="806ac6a6e4648df5">806a</a></td>
      <td><a href="ea32cd90">ea32</a></td>
    </tr>
    <tr>
      <th>6</th>
      <td>v2.12-gpt-6-luna</td>
      <td>0.77(15)</td>
      <td>0.06(12)</td>
      <td>0.10(2)</td>
      <td>—</td>
      <td>—</td>
      <td>0.02(13)</td>
      <td>0.65(13)</td>
      <td>1.00(8)</td>
      <td>0.97(15)</td>
      <td>26.60</td>
      <td>0.003</td>
      <td><a href="8451bbff73197241">8451</a></td>
      <td><a href="77f54b4d">77f5</a></td>
    </tr>
  </tbody>
</table>

2026-11-30 evaluator coverage for the v2.18-qwen3.6:35b winner: P@5 8/15, P@10 1/15, SetP 13/15, CtxR 13/15, Faith 11/15, Rel 15/15. Hit@K was unavailable because no items had single-evidence qrels.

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
      <th>Qwen</th>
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
      <th>3</th>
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
    <tr>
      <th>4</th>
      <td>v2.18-gpt-6-luna</td>
      <td>0.91(28)</td>
      <td>0.10(23)</td>
      <td>0.11(2)</td>
      <td>—</td>
      <td>—</td>
      <td>0.04(24)</td>
      <td>0.59(23)</td>
      <td>0.95(24)</td>
      <td>0.98(28)</td>
      <td>27.59</td>
      <td>0.003</td>
      <td><a href="0b734a45bf8af6c1">0b73</a></td>
      <td><a href="75afee7d">75af</a></td>
    </tr>
    <tr>
      <th>5</th>
      <td>v2.3-gpt-6-luna</td>
      <td>0.89(28)</td>
      <td>0.11(21)</td>
      <td>0.15(2)</td>
      <td>—</td>
      <td>—</td>
      <td>0.05(24)</td>
      <td>0.62(23)</td>
      <td>0.96(24)</td>
      <td>0.97(28)</td>
      <td>12.46</td>
      <td>0.001</td>
      <td><a href="833fe4ec4d1f8528">833f</a></td>
      <td><a href="7e6ac174">7e6a</a></td>
    </tr>
    <tr>
      <th>6</th>
      <td>v2.20-gpt-6-luna (27+1 retry)</td>
      <td>0.88(28)</td>
      <td>0.14(22)</td>
      <td>0.14(5)</td>
      <td>—</td>
      <td>—</td>
      <td>0.07(24)</td>
      <td>0.61(23)</td>
      <td>0.99(23)</td>
      <td>0.93(28)</td>
      <td>11.33</td>
      <td>0.001</td>
      <td><a href="082840065889f95f">0828</a> + <a href="8c9083eb0e42ed07">8c90</a></td>
      <td><a href="d77f50a8">d77f</a> + <a href="6a4df1a5">6a4d</a></td>
    </tr>
  </tbody>
</table>

The v2.20 row combines the 27 successful items from its full-dataset execution with the successful retry for the remaining item; metrics use one score per dataset item.

2026-11-13 evaluator coverage for the previous v2.13-qwen3.6:35b winner: P@5 18/28, P@10 4/28, SetP 24/28, CtxR 23/28, Faith 17/28, Rel 28/28. Faithfulness was unavailable on 11 traces because of answer-path or rewrite guards.

2026-11-30 evaluator coverage for the v2.18-qwen3.6:35b winner: P@5 20/28, P@10 7/28, SetP 24/28, CtxR 23/28, Faith 21/28, Rel 28/28. Hit@K was unavailable because no items had single-evidence qrels.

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
      <th>Qwen</th>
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
      <td>v2.20-qwen4:35b-a3b</td>
      <td>0.91(11)</td>
      <td>0.06(5)</td>
      <td>0.06(2)</td>
      <td>—</td>
      <td>—</td>
      <td>0.05(9)</td>
      <td>0.78(9)</td>
      <td>0.94(7)</td>
      <td>0.94(9)</td>
      <td>41.44</td>
      <td>0.000</td>
      <td><a href="ea0e89b8936df576">ea0e</a></td>
      <td><a href="0051c93e-6c8e-4182-8791-dc92fdd174c9">0051</a></td>
    </tr>
    <tr>
      <th>6</th>
      <td>v2.20-gpt-6-luna†</td>
      <td>0.78(11)</td>
      <td>0.05(6)</td>
      <td>0.03(3)</td>
      <td>—</td>
      <td>—</td>
      <td>0.06(9)</td>
      <td>0.72(9)</td>
      <td>1.00(7)</td>
      <td>0.94(9)</td>
      <td>10.32</td>
      <td>0.003</td>
      <td><a href="823a133d6522169f">823a</a></td>
      <td><a href="b114d923">b114</a></td>
    </tr>
  </tbody>
</table>

The v2.20-qwen4:35b-a3b rows are sequential local Ollama runs with all application cache layers refreshed. The agent context window was 16,384 tokens; quality metrics were judged by qwen3.6:35b. Two Additional Questions items had no qrels and were omitted from retrieval and answer-quality metrics. Local inference has no recorded provider charge, shown as $0.000 per question.

† The daggered v2.20 rows summarize the full-dataset combined speed experiments, executed as derived v2.19 runs before registration. Their speed settings match v2.20; those runs additionally disabled OpenAI prompt caching and bypassed application caches. The released v2.20 catalog leaves provider prompt caching enabled. Latency and cost are therefore cache-free experiment measurements, not expected default-cache timings. Quality-metric counts vary because qrels or trace paths do not support every measure.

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
      <th>Qwen</th>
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
      <th>2</th>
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
      <th>3</th>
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
