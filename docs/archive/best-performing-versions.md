# Best-performing pipeline versions

Grouped by corpora and datasets.

Values are means per group.

<br>

<h2 style="margin-top: 3.2em; margin-bottom: 0.4em;">Corpora: Millennium Series</h2>

<h3 style="margin-top: 1.2em; margin-bottom: 0.2em;">Dataset: QA.csv</h3>
<table width="100%" style="margin-top: 0; margin-bottom: 2.4em;">
  <thead>
    <tr>
      <th rowspan="2" align="center">Rank</th>
      <th rowspan="2" align="left" width="24%" style="min-width: 16em; white-space: nowrap;">Pipeline-model</th>
      <th rowspan="2" align="right">Correctness</th>
      <th colspan="1" align="center">Retrieval results</th>
      <th colspan="2" align="center">Assembled context</th>
      <th colspan="2" align="center">Answer quality</th>
      <th rowspan="2" align="right">Latency (s)</th>
      <th rowspan="2" align="right">TTFT (s)</th>
      <th rowspan="2" align="right">Est. cost (USD/question)</th>
      <th rowspan="2" align="center">Experiment ID</th>
      <th rowspan="2" align="center">Execution ID</th>
    </tr>
    <tr>
      <th align="right">P5</th>
      <th align="right">SetP</th>
      <th align="right">CtxR</th>
      <th align="right">Faith</th>
      <th align="right">Rel</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <th align="center">1</th>
      <td align="left" style="white-space: nowrap;">v2.51-qwen4:35b-a3b</td>
      <td align="right">0.97(36)</td>
      <td align="right">0.10(2)</td>
      <td align="right">0.11(5)</td>
      <td align="right">0.38(5)</td>
      <td align="right">0.99(19)</td>
      <td align="right">0.92(36)</td>
      <td align="right">8.62</td>
      <td align="right">—</td>
      <td align="right">0.000</td>
      <td align="center"><a href="78014038c0cd4584">7801</a></td>
      <td align="center"><a href="8e6953e4-2ad9-4c57-9858-18327998acdb">8e69</a></td>
    </tr>
    <tr>
      <th align="center">2</th>
      <td align="left" style="white-space: nowrap;">v2.33-qwen4:35b-a3b</td>
      <td align="right">0.95(36)</td>
      <td align="right">0.25(4)</td>
      <td align="right">0.12(5)</td>
      <td align="right">0.58(5)</td>
      <td align="right">0.99(23)</td>
      <td align="right">0.92(36)</td>
      <td align="right">10.22</td>
      <td align="right">—</td>
      <td align="right">0.000</td>
      <td align="center"><a href="cb6af01e2d0cafee">cb6a</a></td>
      <td align="center"><a href="08c638b7-cd1e-43f1-9266-4e29768ab1e2">08c6</a></td>
    </tr>
    <tr>
      <th align="center">3</th>
      <td align="left" style="white-space: nowrap;">📌 v2.65-qwen4:35b-a3b</td>
      <td align="right">0.94(36)</td>
      <td align="right">0.29(4)</td>
      <td align="right">0.16(5)</td>
      <td align="right">0.45(5)</td>
      <td align="right">0.94(19)</td>
      <td align="right">0.92(36)</td>
      <td align="right">8.56</td>
      <td align="right">5.85</td>
      <td align="right">0.000</td>
      <td align="center"><a href="aa3fb343f039fbbe">aa3f</a></td>
      <td align="center"><a href="680975f4-5b1f-4f50-8441-26df0099a596">6809</a></td>
    </tr>
    <tr>
      <th align="center">4</th>
      <td align="left" style="white-space: nowrap;">v2.20-gpt-6-luna</td>
      <td align="right">0.92(36)</td>
      <td align="right">0.49(5)</td>
      <td align="right">0.24(5)</td>
      <td align="right">0.80(5)</td>
      <td align="right">0.90(31)</td>
      <td align="right">0.92(36)</td>
      <td align="right">10.39</td>
      <td align="right">—</td>
      <td align="right">0.001</td>
      <td align="center"><a href="544025b5811a05c6">5440</a></td>
      <td align="center"><a href="bc42ea70">bc42</a></td>
    </tr>
    <tr>
      <th align="center">5</th>
      <td align="left" style="white-space: nowrap;">v2.12-gpt-6-luna</td>
      <td align="right">0.91(36)</td>
      <td align="right">0.34(28)</td>
      <td align="right">0.16(30)</td>
      <td align="right">0.61(30)</td>
      <td align="right">0.91(36)</td>
      <td align="right">0.89(36)</td>
      <td align="right">23.23</td>
      <td align="right">—</td>
      <td align="right">0.002</td>
      <td align="center"><a href="764cc2418408a4ea">764c</a></td>
      <td align="center"><a href="d5e9c5ad">d5e9</a></td>
    </tr>
  </tbody>
</table>

<br>

<h3 style="margin-top: 3.5em; margin-bottom: 0.2em;">Dataset: set3</h3>
<table width="100%" style="margin-top: 0; margin-bottom: 2.4em;">
  <thead>
    <tr>
      <th rowspan="2" align="center">Rank</th>
      <th rowspan="2" align="left" width="24%" style="min-width: 16em; white-space: nowrap;">Pipeline-model</th>
      <th rowspan="2" align="right">Correctness</th>
      <th colspan="1" align="center">Retrieval results</th>
      <th colspan="2" align="center">Assembled context</th>
      <th colspan="2" align="center">Answer quality</th>
      <th rowspan="2" align="right">Latency (s)</th>
      <th rowspan="2" align="right">TTFT (s)</th>
      <th rowspan="2" align="right">Est. cost (USD/question)</th>
      <th rowspan="2" align="center">Experiment ID</th>
      <th rowspan="2" align="center">Execution ID</th>
    </tr>
    <tr>
      <th align="right">P5</th>
      <th align="right">SetP</th>
      <th align="right">CtxR</th>
      <th align="right">Faith</th>
      <th align="right">Rel</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <th align="center">1</th>
      <td align="left" style="white-space: nowrap;">v2.51-qwen4:35b-a3b</td>
      <td align="right">0.98(15)</td>
      <td align="right">0.14(8)</td>
      <td align="right">0.05(13)</td>
      <td align="right">0.69(13)</td>
      <td align="right">1.00(15)</td>
      <td align="right">1.00(15)</td>
      <td align="right">13.38</td>
      <td align="right">—</td>
      <td align="right">0.000</td>
      <td align="center"><a href="03f0642d0a7590ea">03f0</a></td>
      <td align="center"><a href="de3e9bde-458d-407c-9ede-aef5ba316cc0">de3e</a></td>
    </tr>
    <tr>
      <th align="center">2</th>
      <td align="left" style="white-space: nowrap;">v2.20-qwen4:35b-a3b</td>
      <td align="right">0.93(15)</td>
      <td align="right">0.07(13)</td>
      <td align="right">0.04(13)</td>
      <td align="right">0.85(13)</td>
      <td align="right">0.76(13)</td>
      <td align="right">1.00(15)</td>
      <td align="right">44.15</td>
      <td align="right">—</td>
      <td align="right">0.000</td>
      <td align="center"><a href="e790d30a09acb5dc">e790</a></td>
      <td align="center"><a href="189cc727-8460-46e1-af03-20e01dfe756d">189c</a></td>
    </tr>
    <tr>
      <th align="center">3</th>
      <td align="left" style="white-space: nowrap;">v2.16-gpt-6-luna</td>
      <td align="right">0.90(15)</td>
      <td align="right">0.09(13)</td>
      <td align="right">0.04(13)</td>
      <td align="right">0.85(13)</td>
      <td align="right">0.97(9)</td>
      <td align="right">0.94(15)</td>
      <td align="right">29.97</td>
      <td align="right">—</td>
      <td align="right">0.003</td>
      <td align="center"><a href="37ebe85de2796617">37eb</a></td>
      <td align="center"><a href="2bfa8acb">2bfa</a></td>
    </tr>
    <tr>
      <th align="center">4</th>
      <td align="left" style="white-space: nowrap;">v2.18-gpt-6-luna</td>
      <td align="right">0.88(15)</td>
      <td align="right">0.10(13)</td>
      <td align="right">0.04(13)</td>
      <td align="right">0.77(13)</td>
      <td align="right">0.95(15)</td>
      <td align="right">0.97(15)</td>
      <td align="right">31.36</td>
      <td align="right">—</td>
      <td align="right">0.004</td>
      <td align="center"><a href="341887bb49c414d9">3418</a></td>
      <td align="center"><a href="24a6e548">24a6</a></td>
    </tr>
    <tr>
      <th align="center">5</th>
      <td align="left" style="white-space: nowrap;">📌 v2.65-qwen4:35b-a3b</td>
      <td align="right">0.86(15)</td>
      <td align="right">0.11(9)</td>
      <td align="right">0.05(13)</td>
      <td align="right">0.69(13)</td>
      <td align="right">1.00(12)</td>
      <td align="right">1.00(15)</td>
      <td align="right">14.10</td>
      <td align="right">9.05</td>
      <td align="right">0.000</td>
      <td align="center"><a href="c62b1455f16ca220">c62b</a></td>
      <td align="center"><a href="8b7e645b-73f6-4660-a206-677f6a8301f4">8b7e</a></td>
    </tr>
  </tbody>
</table>

<br>

<h3 style="margin-top: 3.5em; margin-bottom: 0.2em;">Dataset: right-set-3</h3>
<table width="100%" style="margin-top: 0; margin-bottom: 2.4em;">
  <thead>
    <tr>
      <th rowspan="2" align="center">Rank</th>
      <th rowspan="2" align="left" width="24%" style="min-width: 16em; white-space: nowrap;">Pipeline-model</th>
      <th rowspan="2" align="right">Correctness</th>
      <th colspan="1" align="center">Retrieval results</th>
      <th colspan="2" align="center">Assembled context</th>
      <th colspan="2" align="center">Answer quality</th>
      <th rowspan="2" align="right">Latency (s)</th>
      <th rowspan="2" align="right">TTFT (s)</th>
      <th rowspan="2" align="right">Est. cost (USD/question)</th>
      <th rowspan="2" align="center">Experiment ID</th>
      <th rowspan="2" align="center">Execution ID</th>
    </tr>
    <tr>
      <th align="right">P5</th>
      <th align="right">SetP</th>
      <th align="right">CtxR</th>
      <th align="right">Faith</th>
      <th align="right">Rel</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <th align="center">1</th>
      <td align="left" style="white-space: nowrap;">📌 v2.65-qwen4:35b-a3b</td>
      <td align="right">0.99(28)</td>
      <td align="right">0.13(12)</td>
      <td align="right">0.07(24)</td>
      <td align="right">0.65(23)</td>
      <td align="right">0.92(22)</td>
      <td align="right">1.00(28)</td>
      <td align="right">11.45</td>
      <td align="right">6.62</td>
      <td align="right">0.000</td>
      <td align="center"><a href="d9332ea162e71dd4">d933</a></td>
      <td align="center"><a href="41d9028b-409b-4098-baeb-da76e865b8c0">41d9</a></td>
    </tr>
    <tr>
      <th align="center">2</th>
      <td align="left" style="white-space: nowrap;">v2.20-qwen4:35b-a3b</td>
      <td align="right">0.97(28)</td>
      <td align="right">0.09(21)</td>
      <td align="right">0.04(24)</td>
      <td align="right">0.63(23)</td>
      <td align="right">0.85(23)</td>
      <td align="right">1.00(28)</td>
      <td align="right">41.62</td>
      <td align="right">—</td>
      <td align="right">0.000</td>
      <td align="center"><a href="1425910c03f324f3">1425</a></td>
      <td align="center"><a href="68ba4fdd-89b3-49bd-9db5-64245f2fae9a">68ba</a></td>
    </tr>
    <tr>
      <th align="center">3</th>
      <td align="left" style="white-space: nowrap;">v2.51-qwen4:35b-a3b</td>
      <td align="right">0.94(28)</td>
      <td align="right">0.13(13)</td>
      <td align="right">0.06(24)</td>
      <td align="right">0.61(23)</td>
      <td align="right">1.00(23)</td>
      <td align="right">1.00(28)</td>
      <td align="right">12.07</td>
      <td align="right">—</td>
      <td align="right">0.000</td>
      <td align="center"><a href="91721541480eb8ce">9172</a></td>
      <td align="center"><a href="65a15231-f07d-41a6-805d-cc2a0cb099b5">65a1</a></td>
    </tr>
    <tr>
      <th align="center">4</th>
      <td align="left" style="white-space: nowrap;">v2.18-qwen3.6:35b</td>
      <td align="right">0.94(28)</td>
      <td align="right">0.10(20)</td>
      <td align="right">0.03(24)</td>
      <td align="right">0.54(23)</td>
      <td align="right">0.81(21)</td>
      <td align="right">0.97(28)</td>
      <td align="right">56.78</td>
      <td align="right">—</td>
      <td align="right">0.000</td>
      <td align="center"><a href="b5ac817313a68399">b5ac</a></td>
      <td align="center"><a href="754174c1">7541</a></td>
    </tr>
    <tr>
      <th align="center">5</th>
      <td align="left" style="white-space: nowrap;">v2.33-qwen4:35b-a3b</td>
      <td align="right">0.93(28)</td>
      <td align="right">0.08(17)</td>
      <td align="right">0.05(24)</td>
      <td align="right">0.59(23)</td>
      <td align="right">1.00(26)</td>
      <td align="right">0.96(28)</td>
      <td align="right">14.75</td>
      <td align="right">—</td>
      <td align="right">0.000</td>
      <td align="center"><a href="2d1cfe33471cd974">2d1c</a></td>
      <td align="center"><a href="ea436f77-bf3f-434a-9f5a-ff397f539b35">ea43</a></td>
    </tr>
  </tbody>
</table>

<br>

<h3 style="margin-top: 3.5em; margin-bottom: 0.2em;">Dataset: Additional Questions</h3>
<table width="100%" style="margin-top: 0; margin-bottom: 2.4em;">
  <thead>
    <tr>
      <th rowspan="2" align="center">Rank</th>
      <th rowspan="2" align="left" width="24%" style="min-width: 16em; white-space: nowrap;">Pipeline-model</th>
      <th rowspan="2" align="right">Correctness</th>
      <th colspan="1" align="center">Retrieval results</th>
      <th colspan="2" align="center">Assembled context</th>
      <th colspan="2" align="center">Answer quality</th>
      <th rowspan="2" align="right">Latency (s)</th>
      <th rowspan="2" align="right">TTFT (s)</th>
      <th rowspan="2" align="right">Est. cost (USD/question)</th>
      <th rowspan="2" align="center">Experiment ID</th>
      <th rowspan="2" align="center">Execution ID</th>
    </tr>
    <tr>
      <th align="right">P5</th>
      <th align="right">SetP</th>
      <th align="right">CtxR</th>
      <th align="right">Faith</th>
      <th align="right">Rel</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <th align="center">1</th>
      <td align="left" style="white-space: nowrap;">v2.16-gpt-6-luna</td>
      <td align="right">1.00(9)</td>
      <td align="right">0.09(6)</td>
      <td align="right">0.06(9)</td>
      <td align="right">0.94(9)</td>
      <td align="right">0.92(6)</td>
      <td align="right">1.00(9)</td>
      <td align="right">28.71</td>
      <td align="right">—</td>
      <td align="right">0.003</td>
      <td align="center"><a href="4411d1a1728f4990">4411</a></td>
      <td align="center"><a href="4bcb3bce">4bcb</a></td>
    </tr>
    <tr>
      <th align="center">2</th>
      <td align="left" style="white-space: nowrap;">v2.12-qwen3.6:35b</td>
      <td align="right">0.99(8)</td>
      <td align="right">0.08(4)</td>
      <td align="right">0.04(8)</td>
      <td align="right">0.69(8)</td>
      <td align="right">0.74(6)</td>
      <td align="right">0.94(8)</td>
      <td align="right">54.50</td>
      <td align="right">—</td>
      <td align="right">N/A</td>
      <td align="center"><a href="b2e7fb1676745447">b2e7</a></td>
      <td align="center"><a href="090606b4">0906</a></td>
    </tr>
    <tr>
      <th align="center">3</th>
      <td align="left" style="white-space: nowrap;">v2.2-qwen3:8b</td>
      <td align="right">0.98(8)</td>
      <td align="right">0.10(6)</td>
      <td align="right">0.04(8)</td>
      <td align="right">0.81(8)</td>
      <td align="right">—</td>
      <td align="right">1.00(8)</td>
      <td align="right">36.06</td>
      <td align="right">—</td>
      <td align="right">—</td>
      <td align="center"><a href="4a467771e91507c9">4a46</a></td>
      <td align="center"><a href="a684db5d">a684</a></td>
    </tr>
    <tr>
      <th align="center">4</th>
      <td align="left" style="white-space: nowrap;">v2.3-gpt-6-luna</td>
      <td align="right">0.95(8)</td>
      <td align="right">0.13(4)</td>
      <td align="right">0.30(8)</td>
      <td align="right">0.88(8)</td>
      <td align="right">1.00(6)</td>
      <td align="right">0.91(8)</td>
      <td align="right">11.09</td>
      <td align="right">—</td>
      <td align="right">0.001</td>
      <td align="center"><a href="49f6f90f2223667a">49f6</a></td>
      <td align="center"><a href="6494f50f">6494</a></td>
    </tr>
    <tr>
      <th align="center">5</th>
      <td align="left" style="white-space: nowrap;">v2.51-qwen4:35b-a3b</td>
      <td align="right">0.93(11)</td>
      <td align="right">0.13(7)</td>
      <td align="right">0.05(9)</td>
      <td align="right">0.78(9)</td>
      <td align="right">1.00(10)</td>
      <td align="right">1.00(11)</td>
      <td align="right">12.59</td>
      <td align="right">—</td>
      <td align="right">0.000</td>
      <td align="center"><a href="9359107be61f3ea1">9359</a></td>
      <td align="center"><a href="e2c37aee-4a1e-4361-a30b-64658ce19068">e2c3</a></td>
    </tr>
  </tbody>
</table>

---

<br>

<h2 style="margin-top: 3.2em; margin-bottom: 0.4em;">Corpora: The Alienist <em>(held-out test set)</em></h2>

<h3 style="margin-top: 1.2em; margin-bottom: 0.2em;">Dataset: set-1</h3>
<table width="100%" style="margin-top: 0; margin-bottom: 2.4em;">
  <thead>
    <tr>
      <th rowspan="2" align="center">Rank</th>
      <th rowspan="2" align="left" width="24%" style="min-width: 16em; white-space: nowrap;">Pipeline-model</th>
      <th rowspan="2" align="right">Correctness</th>
      <th colspan="1" align="center">Retrieval results</th>
      <th colspan="2" align="center">Assembled context</th>
      <th colspan="2" align="center">Answer quality</th>
      <th rowspan="2" align="right">Latency (s)</th>
      <th rowspan="2" align="right">TTFT (s)</th>
      <th rowspan="2" align="right">Est. cost (USD/question)</th>
      <th rowspan="2" align="center">Experiment ID</th>
      <th rowspan="2" align="center">Execution ID</th>
    </tr>
    <tr>
      <th align="right">P5</th>
      <th align="right">SetP</th>
      <th align="right">CtxR</th>
      <th align="right">Faith</th>
      <th align="right">Rel</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <th align="center">1</th>
      <td align="left" style="white-space: nowrap;">📌 v2.65-qwen4:35b-a3b</td>
      <td align="right">0.96(14)</td>
      <td align="right">0.09(11)</td>
      <td align="right">0.07(14)</td>
      <td align="right">0.52(14)</td>
      <td align="right">1.00(13)</td>
      <td align="right">1.00(14)</td>
      <td align="right">12.98</td>
      <td align="right">8.34</td>
      <td align="right">0.000</td>
      <td align="center"><a href="8fd02309b189d602">8fd0</a></td>
      <td align="center"><a href="5d96c75c-990f-4f63-b748-e821f2deae26">5d96</a></td>
    </tr>
    <tr>
      <th align="center">2</th>
      <td align="left" style="white-space: nowrap;">v2.51-qwen4:35b-a3b</td>
      <td align="right">0.86(14)</td>
      <td align="right">0.10(11)</td>
      <td align="right">0.08(14)</td>
      <td align="right">0.55(14)</td>
      <td align="right">1.00(13)</td>
      <td align="right">1.00(14)</td>
      <td align="right">12.46</td>
      <td align="right">—</td>
      <td align="right">0.000</td>
      <td align="center"><a href="73137409e30f9501">7313</a></td>
      <td align="center"><a href="107242ef-8fcd-4ca0-8ca3-e916c3fbeafe">1072</a></td>
    </tr>
    <tr>
      <th align="center">3</th>
      <td align="left" style="white-space: nowrap;">v2.12-gpt-6-luna</td>
      <td align="right">0.82(14)</td>
      <td align="right">0.09(13)</td>
      <td align="right">0.04(14)</td>
      <td align="right">0.49(14)</td>
      <td align="right">0.95(7)</td>
      <td align="right">0.91(14)</td>
      <td align="right">33.67</td>
      <td align="right">—</td>
      <td align="right">0.003</td>
      <td align="center"><a href="edfdc512a36c8a81">edfd</a></td>
      <td align="center"><a href="f5eddd27">f5ed</a></td>
    </tr>
    <tr>
      <th align="center">4</th>
      <td align="left" style="white-space: nowrap;">v2.12-qwen3.6:35b</td>
      <td align="right">0.81(13)</td>
      <td align="right">0.10(14)</td>
      <td align="right">0.05(14)</td>
      <td align="right">0.53(14)</td>
      <td align="right">0.88(5)</td>
      <td align="right">1.00(8)</td>
      <td align="right">131.52</td>
      <td align="right">—</td>
      <td align="right">N/A</td>
      <td align="center"><a href="8cf247970106ba60">8cf2</a></td>
      <td align="center"><a href="43d7cdf4">43d7</a></td>
    </tr>
    <tr>
      <th align="center">5</th>
      <td align="left" style="white-space: nowrap;">v2.16-gpt-6-luna</td>
      <td align="right">0.64(14)</td>
      <td align="right">0.10(12)</td>
      <td align="right">0.05(14)</td>
      <td align="right">0.52(14)</td>
      <td align="right">0.84(14)</td>
      <td align="right">0.99(14)</td>
      <td align="right">35.99</td>
      <td align="right">—</td>
      <td align="right">0.003</td>
      <td align="center"><a href="0f71d5a9a184ffbf">0f71</a> + <a href="2b9a46f6f6f76077">2b9a</a></td>
      <td align="center"><a href="b34a7191">b34a</a> + <a href="4afdd853">4afd</a></td>
    </tr>
  </tbody>
</table>

---

<br>

<h2 style="margin-top: 3.2em; margin-bottom: 0.5em;">Metric abbreviations</h2>

- **P5 (Precision@5)**: The proportion of relevant passages among the top 5 retrieved results (signal-to-noise ratio).
- **Recall@K**: The proportion of all relevant passages that appear within the top K retrieved results. This is a retrieval diagnostic; it is not one of the table columns.
- **SetP (Context Precision / Set Precision)**: The proportion of retrieved passages in the deduplicated set that are relevant to the query (signal-to-noise ratio).
- **CtxR (Context Recall)**: Whether retrieval surfaced all the necessary information or ground-truth passages required to answer the question; measured here as the share of direct gold passages found in the retrieved set.
- **Faith (Faithfulness)**: The share of answer claims supported by the retrieved evidence.
- **Rel (Relevancy)**: The judge score for whether the answer addresses the question, regardless of factual correctness.
- **Latency (s)**: Mean per-question query-and-answer time in seconds.
- **TTFT (s)**: Mean time to first answer token in seconds for live-streamed LLM answers (`—` for runs recorded before TTFT instrumentation).
- **Est. cost (USD/question)**: Recorded query-agent inference cost divided by the number of questions with recorded usage.
