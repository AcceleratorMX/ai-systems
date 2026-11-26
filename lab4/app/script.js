let currentMode = 'study';
let abortController = null;

const PRESETS = {
  study: [
    { label: "ООП: Інкапсуляція", text: "Інкапсуляція — це приховування внутрішнього стану об'єкта та надання доступу до нього лише через публічні методи (геттери/сеттери). Це дозволяє захистити цілісність даних." },
    { label: "Алгоритми: Стек", text: "Стек — це структура даних, що працює за принципом LIFO (Last In, First Out — останнім прийшов, першим пішов). Основні операції: push (додавання) та pop (видалення з вершини)." },
    { label: "Мережі: TCP vs UDP", text: "TCP гарантує доставку пакетів, зберігає їхній порядок і встановлює з'єднання (трьохетапне рукостискання). UDP транслює пакети без гарантії доставки й без встановлення з'єднання, проте має мінімальну затримку." }
  ],
  code: [
    { label: "Факторіал", text: "def factorial(n):\n    if n < 0:\n        raise ValueError('n must be >= 0')\n    return 1 if n <= 1 else n * factorial(n - 1)" },
    { label: "Паліндром", text: "def is_palindrome(s: str) -> bool:\n    cleaned = ''.join(c.lower() for c in s if c.isalnum())\n    return cleaned == cleaned[::-1]" },
    { label: "Помилка ділення на нуль", text: "def calculate_average(numbers):\n    return sum(numbers) / len(numbers)" }
  ],
  chat: [
    { label: "Що таке квантизація?", text: "Поясни простими словами студентові першого курсу, що таке квантизація мовних моделей і навіщо вона потрібна." },
    { label: "KV-кеш", text: "Поясни, чому KV-кеш у трансформерах займає так багато пам'яті під час генерації і як це залежить від довжини контексту." }
  ]
};

async function loadHardwareInfo() {
  try {
    const res = await fetch('/api/hardware');
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const hw = await res.json();
    document.getElementById('hwGpu').textContent = hw.gpu;
    document.getElementById('hwCpu').textContent = hw.cpu;
    document.getElementById('hwRam').textContent = hw.ram;
  } catch (e) {
    document.getElementById('hwGpu').textContent = 'Не визначено';
    document.getElementById('hwCpu').textContent = 'Не визначено';
    document.getElementById('hwRam').textContent = 'Не визначено';
  }
}

function updatePresets() {
  const container = document.getElementById('presetsContainer');
  container.innerHTML = '';
  PRESETS[currentMode].forEach(p => {
    const btn = document.createElement('button');
    btn.className = 'preset-btn';
    btn.textContent = p.label;
    btn.onclick = () => {
      document.getElementById('userInput').value = p.text;
    };
    container.appendChild(btn);
  });
}

function switchMode(mode) {
  currentMode = mode;
  document.querySelectorAll('.mode-tab').forEach(t => {
    t.classList.toggle('active', t.getAttribute('data-mode') === mode);
  });
  const title = document.getElementById('panelTitle');
  const input = document.getElementById('userInput');
  if (mode === 'study') {
    title.textContent = 'Вхідний матеріал для карток і тестування';
    input.placeholder = 'Введіть текст конспекту або фрагмент лекції...';
  } else if (mode === 'code') {
    title.textContent = 'Вхідний фрагмент коду для перевірки';
    input.placeholder = 'Вставте функцію Python, C# або JavaScript...';
  } else {
    title.textContent = 'Повідомлення для асистента';
    input.placeholder = 'Поставте запитання моделі...';
  }
  updatePresets();
}

// Ping Ollama status
async function checkServer() {
  const baseUrl = document.getElementById('apiUrlInput').value.replace(/\/v1\/?$/, '');
  const dot = document.getElementById('statusDot');
  const text = document.getElementById('statusText');
  try {
    const res = await fetch(`${baseUrl}/api/version`, { method: 'GET' });
    if (res.ok) {
      const data = await res.json();
      dot.className = 'status-dot online';
      text.textContent = `Ollama Online (v${data.version})`;
      hideError();
    } else {
      throw new Error('Server returned ' + res.status);
    }
  } catch (e) {
    dot.className = 'status-dot offline';
    text.textContent = 'Ollama Offline';
    showError('Не вдалося зʼєднатися з Ollama API за адресою ' + baseUrl + '. Переконайтеся, що сервер Ollama запущено.');
  }
}

function showError(msg) {
  const b = document.getElementById('errorBanner');
  document.getElementById('errorMessage').innerHTML = msg;
  b.style.display = 'flex';
}

function hideError() {
  document.getElementById('errorBanner').style.display = 'none';
}

function buildSystemPrompt() {
  if (currentMode === 'study') {
    return "Ти — експертний навчальний асистент. Твоє завдання: на основі наданого користувачем матеріалу створити: 1) 3 картки запитання-відповідь для повторення; 2) Одне якісне тестове питання з 4 варіантами відповідей (A, B, C, D) та зазначенням правильної відповіді й поясненням. Відповідай українською мовою, чітко й структуровано.";
  } else if (currentMode === 'code') {
    return "Ти — Senior Software Engineer та QA експерт. Проаналізуй наданий код, знайди потенційні помилки, крайові випадки (edge cases), та напиши надійний набір юніт-тестів за допомогою бібліотеки pytest або unittest. Надай короткий аналіз та готовий код тестів.";
  } else {
    return "Ти — ввічливий, точний та корисний локальний AI-асистент. Відповідай змістовно, стисло та українською мовою.";
  }
}

async function runGeneration() {
  const userText = document.getElementById('userInput').value.trim();
  if (!userText) {
    alert('Будь ласка, введіть запит або оберіть шаблон!');
    return;
  }

  const baseUrl = document.getElementById('apiUrlInput').value.trim();
  const model = document.getElementById('modelSelect').value;
  const temperature = parseFloat(document.getElementById('tempInput').value);
  const max_tokens = parseInt(document.getElementById('maxTokensInput').value);
  const reasoning = document.getElementById('reasoningSelect').value;

  const outputBox = document.getElementById('outputContent');
  outputBox.textContent = '';
  outputBox.classList.add('streaming');

  document.getElementById('generateBtn').disabled = true;
  document.getElementById('stopBtn').disabled = false;
  hideError();

  // Reset metrics
  document.getElementById('metricTTFT').textContent = '—';
  document.getElementById('metricSpeed').textContent = '—';
  document.getElementById('metricTokens').textContent = '—';
  document.getElementById('metricLatency').textContent = '—';

  abortController = new AbortController();

  const payload = {
    model: model,
    messages: [
      { role: 'system', content: buildSystemPrompt() },
      { role: 'user', content: userText }
    ],
    temperature: temperature,
    max_tokens: max_tokens,
    stream: true,
    stream_options: { include_usage: true }
  };

  if (model.includes('qwen3')) {
    payload.reasoning_effort = reasoning;
  }

  const startTime = performance.now();
  let firstTokenTime = null;
  let visibleTokens = 0;
  let totalTokens = 0;
  let fullContent = '';
  let isThinking = false;

  try {
    const response = await fetch(`${baseUrl}/chat/completions`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal: abortController.signal
    });

    if (!response.ok) {
      const errData = await response.text();
      throw new Error(`HTTP помилка ${response.status}: ${errData}`);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop();

      for (const line of lines) {
        const clean = line.trim();
        if (!clean || !clean.startsWith('data:')) continue;
        if (clean === 'data: [DONE]') continue;

        try {
          const parsed = JSON.parse(clean.substring(5).trim());
          if (parsed.choices && parsed.choices.length > 0) {
            const delta = parsed.choices[0].delta;
            const reasoningChunk = delta && (delta.reasoning || delta.reasoning_content);

            if (reasoningChunk && firstTokenTime === null) {
              if (!isThinking) {
                isThinking = true;
                outputBox.textContent = 'Модель аналізує задачу (Reasoning)...';
              }
            }

            if (delta && delta.content) {
              if (firstTokenTime === null) {
                firstTokenTime = performance.now();
                const ttftSec = ((firstTokenTime - startTime) / 1000).toFixed(2);
                document.getElementById('metricTTFT').textContent = ttftSec + 'с';
              }
              fullContent += delta.content;
              outputBox.textContent = fullContent;
              visibleTokens++;
              totalTokens = visibleTokens;

              const elapsedDecode = (performance.now() - firstTokenTime) / 1000;
              if (elapsedDecode > 0) {
                document.getElementById('metricSpeed').textContent = (visibleTokens / elapsedDecode).toFixed(1);
              }
            }
          }
          if (parsed.usage && parsed.usage.completion_tokens) {
            totalTokens = parsed.usage.completion_tokens;
          }
        } catch (err) {
          // chunk parse ignore
        }
      }
    }

    const endTime = performance.now();
    const totalDuration = ((endTime - startTime) / 1000).toFixed(2);
    document.getElementById('metricLatency').textContent = totalDuration;
    document.getElementById('metricTokens').textContent = totalTokens;

    if (totalDuration > 0 && totalTokens > 0) {
      document.getElementById('metricSpeed').textContent = (totalTokens / parseFloat(totalDuration)).toFixed(1);
    }
  } catch (err) {
    if (err.name === 'AbortError') {
      outputBox.textContent += '\n\n[Генерацію зупинено користувачем]';
    } else {
      showError(`Помилка генерації: ${err.message}. Перевірте налаштування та модель.`);
      outputBox.textContent = `Помилка: ${err.message}`;
    }
  } finally {
    outputBox.classList.remove('streaming');
    document.getElementById('generateBtn').disabled = false;
    document.getElementById('stopBtn').disabled = true;
    abortController = null;
  }
}

function stopGeneration() {
  if (abortController) {
    abortController.abort();
  }
}

function clearInput() {
  document.getElementById('userInput').value = '';
}

function copyOutput() {
  const text = document.getElementById('outputContent').textContent;
  navigator.clipboard.writeText(text).then(() => {
    alert('Відповідь скопійовано в буфер обміну!');
  });
}

function downloadMarkdown() {
  const text = document.getElementById('outputContent').textContent;
  const blob = new Blob([text], { type: 'text/markdown;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `study_assist_${Date.now()}.md`;
  a.click();
}

// Sliders & reasoning sync
document.getElementById('tempInput').addEventListener('input', e => {
  document.getElementById('tempVal').textContent = e.target.value;
});
document.getElementById('maxTokensInput').addEventListener('input', e => {
  document.getElementById('maxTokensVal').textContent = e.target.value;
});
document.getElementById('reasoningSelect').addEventListener('change', e => {
  const slider = document.getElementById('maxTokensInput');
  if (e.target.value !== 'none' && parseInt(slider.value) < 2500) {
    slider.value = 2500;
    document.getElementById('maxTokensVal').textContent = '2500';
  }
});

// Init
updatePresets();
loadHardwareInfo();
checkServer();
setInterval(checkServer, 10000);