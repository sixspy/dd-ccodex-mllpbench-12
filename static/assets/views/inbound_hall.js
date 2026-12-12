(function () {
  const SB = "\x0b"; // MLLP 起始块 VT
  const EB = "\x1c"; // MLLP 结束块 FS
  const CR = "\r";   // 结束块后的 CR

function mllpFrame(body) {
    return SB + body + EB + CR;
  }

  function toBase64(text) {
    const bytes = new TextEncoder().encode(text);
    let bin = "";
    bytes.forEach(function (b) {
      bin += String.fromCharCode(b);
    });
    return btoa(bin);
  }

  window.InboundHallView = {
    props: ["tokenReady"],
    emits: ["ingested"],
    data: function () {
      return {
        payload: "",
        facility: "LAB",
        busy: false,
        lastReport: null,
        hexPreview: "",
        queue: null,
        batchB64: "",
        batchKey: "ML-BAT-12",
        expectedFrames: 3,
        lastBatch: null,
        batchRows: [],
        batchFalseGreen: false,
      };
    },
    mounted: function () {
      this.refreshQueue();
      this.refreshBatches();
    },
    methods: {
      refreshQueue: async function () {
        const res = await window.MllpApi.queueStats();
        if (res.status === 200) {
          this.queue = res.data;
        }
      },
      refreshBatches: async function () {
        const res = await window.MllpApi.batches();
        if (res.status === 200) {
          this.batchRows = res.data.rows || [];
          this.batchFalseGreen = !!res.data.false_green;
        }
      },
      submit: async function () {
        if (!this.payload.trim()) {
          return;
        }
        this.busy = true;
        const res = await window.MllpApi.ingestText(this.payload, this.facility);
        this.busy = false;
        if (res.status === 200 && res.data.report) {
          this.lastReport = res.data.report;
          this.$emit("ingested");
          this.refreshQueue();
        }
      },
      loadSample: async function () {
        this.busy = true;
        const res = await window.MllpApi.ingestSample();
        this.busy = false;
        if (res.data && res.data.payload_text) {
          this.payload = res.data.payload_text;
          this.lastReport = res.data.report;
          this.$emit("ingested");
          this.refreshQueue();
        }
      },
      buildSampleBatch: function (half) {
        const bodies = [
          [
            "MSH|^~\\&|LIS|LAB|HIS|WARD|20261212090000||ORU^R01|ML-BAT-12-01|P|2.5.1|||AL|NE",
            "PID|1||P10001^^^HOSP||张三||19880512|M",
            "OBR|1|ORD1201|ORD1201^LAB|CBC^血常规|||20261212090000|||||||||DR01",
            "OBX|1|NM|WBC^白细胞|1|4.1|10^9/L|4.0-10.0|N|||F",
          ].join(CR),
          [
            "MSH|^~\\&|LIS|LAB|HIS|WARD|20261212090100||ORU^R01|ML-BAT-12-02|P|2.5.1|||AL|NE",
            "PID|1||P10002^^^HOSP||李四||19860303|F",
            "OBR|1|ORD1202|ORD1202^LAB|CBC^血常规|||20261212090100|||||||||DR01",
            "OBX|1|NM|RBC^红细胞|1|5.2|10^12/L|3.5-5.5|N|||F",
          ].join(CR),
          [
            "MSH|^~\\&|LIS|LAB|HIS|WARD|20261212090200||ORU^R01|ML-BAT-12-03|P|2.5.1|||AL|NE",
            "PID|1||P10003^^^HOSP||王五||19900101|M",
            "OBR|1|ORD1203|ORD1203^LAB|CBC^血常规|||20261212090200|||||||||DR01",
            "OBX|1|NM|PLT^血小板|1|180|10^9/L|100-300|N|||F",
          ].join(CR),
        ];
        let stream = "";
        bodies.forEach(
          function (body, idx) {
            if (half && idx === bodies.length - 1) {
              stream += SB + body; // 末帧缺 0x1C 0x0D：半截残帧
            } else {
              stream += mllpFrame(body);
            }
          }
        );
        this.batchB64 = toBase64(stream);
        this.batchKey = "ML-BAT-12";
        this.expectedFrames = 3;
      },
      submitBatch: async function () {
        if (!this.batchB64.trim()) {
          return;
        }
        this.busy = true;
        const res = await window.MllpApi.ingestBytes(
          this.batchB64.trim(),
          this.facility,
          this.batchKey,
          Number(this.expectedFrames) || null
        );
        this.busy = false;
        if (res.status === 200 && res.data.batch) {
          this.lastBatch = res.data.batch;
          this.$emit("ingested");
          this.refreshQueue();
          this.refreshBatches();
        }
      },
      lightClass: function (light) {
        if (light === "green") {
          return "pill ok";
        }
        if (light === "amber") {
          return "pill warn";
        }
        return "pill danger";
      },
      lightText: function (light) {
        return light === "green" ? "齐套绿灯" : light === "amber" ? "杂项黄灯" : "残缺红灯";
      },
    },
    template: `
    <section class="panel inbound-hall">
      <header>
        <h2>入站大厅</h2>
        <p class="muted">粘贴 HL7 文本或加载样本 ORU，经 MLLP 逻辑落册。</p>
      </header>
      <div class="queue-banner" v-if="queue">
        在途深度：{{ queue.depth }}
        <span :class="queue.soft_green ? 'pill ok' : 'pill warn'">软阈 {{ queue.soft_limit }}</span>
        <span :class="queue.batch_green ? 'pill ok' : 'pill danger'">
          批控灯：{{ queue.batch_green ? '无连坐批' : '连坐作废 ' + queue.batch_rejected + ' 批' }}
        </span>
        <span v-if="queue.batch_false_green" class="pill danger">假绿告警</span>
      </div>
      <label>发送设施</label>
      <select v-model="facility">
        <option value="LAB">检验 LAB</option>
        <option value="REG">挂号 REG</option>
        <option value="RIS">放射 RIS</option>
      </select>
      <label>HL7 载荷</label>
      <textarea v-model="payload" rows="8" placeholder="MSH|..."></textarea>
      <div class="actions">
        <button :disabled="busy" @click="submit">提交入站</button>
        <button class="secondary" :disabled="busy" @click="loadSample">注入样本 ORU</button>
      </div>
      <div v-if="lastReport" class="report-box">
        <h3>最近报告</h3>
        <p>控制号：{{ lastReport.control_id }}</p>
        <p>状态：{{ lastReport.status }}</p>
        <p>问题：{{ $root.fmtIssues(lastReport.issues) }}</p>
      </div>

      <div class="report-box batch-console">
        <h3>MLLP 多帧批封包灌入（批控样本 ML-BAT-12）</h3>
        <p class="muted">
          甲路径口径：末帧缺 0x1C 0x0D 的半截批流整批连坐作废，正式落地册零增；
          批聚凑齐面、落地主表、入站状态栏三处同源，残缺批绝不点绿灯。
        </p>
        <div class="actions">
          <button class="secondary" @click="buildSampleBatch(false)">装填齐套批（3 帧）</button>
          <button class="secondary" @click="buildSampleBatch(true)">装填半截批（末帧缺 1C 0D）</button>
        </div>
        <label>批控号 batch_key</label>
        <input v-model="batchKey" placeholder="ML-BAT-12" />
        <label>窗内申报条数 expected_frames</label>
        <input v-model.number="expectedFrames" type="number" min="1" />
        <label>MLLP 字节流（Base64）</label>
        <textarea v-model="batchB64" rows="4" placeholder="粘贴 MLLP 批封包 Base64"></textarea>
        <div class="actions">
          <button :disabled="busy" @click="submitBatch">批灌入解码口</button>
        </div>
        <div v-if="lastBatch" class="batch-verdict">
          <h4>本批判定</h4>
          <p>
            批控号：{{ lastBatch.batch_key }}
            <span :class="lightClass(lastBatch.light)">{{ lightText(lastBatch.light) }}</span>
            <span class="pill" :class="lastBatch.releasable ? 'ok' : 'danger'">
              {{ lastBatch.releasable ? '放行落册' : '整批连坐作废' }}
            </span>
          </p>
          <p>原因码：{{ lastBatch.reason }}；帧数 {{ lastBatch.frame_count }} / 申报 {{ lastBatch.expected_frames }}；落地净增 {{ lastBatch.landed_delta }}</p>
          <p v-if="lastBatch.issues && lastBatch.issues.length">问题：{{ lastBatch.issues.join("、") }}</p>
        </div>
        <h4>批控账本（最近批次）</h4>
        <table v-if="batchRows.length">
          <thead>
            <tr><th>批控号</th><th>灯态</th><th>状态</th><th>帧数</th><th>落地 ID</th><th>原因</th></tr>
          </thead>
          <tbody>
            <tr v-for="row in batchRows" :key="row.id">
              <td>{{ row.batch_key }}</td>
              <td><span :class="lightClass(row.light)">{{ lightText(row.light) }}</span></td>
              <td>{{ row.status_label || row.status }}</td>
              <td>{{ row.frame_count }}/{{ row.expected_frames }}</td>
              <td>{{ row.landed_message_ids }}</td>
              <td>{{ row.reason }}</td>
            </tr>
          </tbody>
        </table>
        <p v-else class="muted">暂无批控记录。</p>
      </div>
    </section>
    `,
  };
})();
