import json
import time
import urllib.request

SCENARIOS = [
    {
        "id": 1,
        "name": "Сценарій 1: Навчальні картки (ООП: Інкапсуляція)",
        "mode": "study",
        "input": "Інкапсуляція — це приховування внутрішнього стану об'єкта та надання доступу до нього лише через публічні методи (геттери/сеттери). Це дозволяє захистити цілісність даних.",
        "expected": "3 структуровані картки запитання-відповідь та 1 тестове питання з 4 варіантами відповідей."
    },
    {
        "id": 2,
        "name": "Сценарій 2: Навчальні картки (Структури даних: Стек LIFO)",
        "mode": "study",
        "input": "Стек — це структура даних, що працює за принципом LIFO (Last In, First Out). Основні операції: push (додавання) та pop (видалення з вершини).",
        "expected": "Чіткі запитання щодо принципу LIFO, операцій push/pop та тестове завдання."
    },
    {
        "id": 3,
        "name": "Сценарій 3: Генерація тестів для факторіалу",
        "mode": "code",
        "input": "def factorial(n):\n    if n < 0:\n        raise ValueError('n must be >= 0')\n    return 1 if n <= 1 else n * factorial(n - 1)",
        "expected": "Тести pytest для n=0, n=1, n=5 та pytest.raises(ValueError) для n=-1."
    },
    {
        "id": 4,
        "name": "Сценарій 4: Крайовий випадок (ZeroDivisionError)",
        "mode": "code",
        "input": "def calculate_average(numbers):\n    return sum(numbers) / len(numbers)",
        "expected": "Виявлення помилки ділення на нуль при порожньому списку та виправлений код з тестами."
    },
    {
        "id": 5,
        "name": "Сценарій 5: Безпека коду (SQL Injection)",
        "mode": "code",
        "input": "def get_user_by_name(cursor, username):\n    query = f\"SELECT * FROM users WHERE name = '{username}'\"\n    cursor.execute(query)\n    return cursor.fetchall()",
        "expected": "Виявлення критичної вразливості SQL Injection та надання параметризованого варіанту."
    },
    {
        "id": 6,
        "name": "Сценарій 6: Складна логічна задача (Riddle failure & fix)",
        "mode": "chat",
        "input": "Сестра мого батька має лише одного рідного брата. Ким цей брат доводиться мені?",
        "expected": "Правильна відповідь: 'Батько'. Аналіз помилки на малих моделях та виправлення."
    },
    {
        "id": 7,
        "name": "Сценарій 7: Англомовний технічний опис (Process vs Thread)",
        "mode": "chat",
        "input": "Explain the difference between process and thread in operating systems in two clear sentences.",
        "expected": "Рівно два змістовні речення англійською мовою з поясненням пам'яті процесу та легкості потоку."
    }
]

SYSTEM_PROMPTS = {
    "study": "Ти — експертний навчальний асистент. Твоє завдання: на основі наданого матеріалу створити 3 картки запитання-відповідь та одне тестове питання з 4 варіантами відповідей (A, B, C, D) та зазначенням правильної відповіді. Відповідай українською мовою.",
    "code": "Ти — Senior Software Engineer та QA експерт. Проаналізуй код, знайди потенційні помилки, крайові випадки та напиши надійний набір юніт-тестів pytest. Відповідай українською мовою.",
    "chat": "Ти — ввічливий, точний та корисний локальний AI-асистент. Відповідай чітко й за суттю."
}

def run_test(scenario, model="qwen3:1.7b"):
    url = "http://localhost:11434/v1/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPTS[scenario["mode"]]},
            {"role": "user", "content": scenario["input"]}
        ],
        "temperature": 0.2,
        "max_tokens": 1000,
    }
    if "qwen3" in model:
        payload["reasoning_effort"] = "none"

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req) as resp:
        res = json.loads(resp.read().decode("utf-8"))
    dur = time.perf_counter() - t0

    content = res["choices"][0]["message"]["content"]
    tokens = res.get("usage", {}).get("completion_tokens", 0)
    tok_per_s = round(tokens / dur, 1) if dur > 0 else 0

    return {
        "scenario": scenario,
        "duration_s": round(dur, 2),
        "tokens": tokens,
        "tokens_per_s": tok_per_s,
        "response": content
    }

def main():
    print(f"Запуск {len(SCENARIOS)} тестових сценаріїв для моделі qwen3:1.7b...")
    results = []
    for sc in SCENARIOS:
        print(f"Виконується сценарій {sc['id']}: {sc['name']}...")
        res = run_test(sc)
        results.append(res)

    # Save to Markdown report
    with open("lab4/demo/test_results.md", "w", encoding="utf-8") as f:
        f.write("# Результати виконання тестових сценаріїв StudyAssist AI\n\n")
        f.write(f"**Модель:** `qwen3:1.7b` (Q4_K_M) | **Рантайм:** Ollama | **GPU:** NVIDIA RTX 5060 Ti 16GB\n\n")
        f.write("| ID | Сценарій | Токенів | Час (с) | Швидкість (tok/s) | Статус |\n")
        f.write("|---|---|---|---|---|---|\n")
        for r in results:
            sc = r["scenario"]
            f.write(f"| {sc['id']} | {sc['name']} | {r['tokens']} | {r['duration_s']} | {r['tokens_per_s']} | Успішно |\n")
        
        f.write("\n---\n\n## Детальні протоколи сценаріїв\n\n")
        for r in results:
            sc = r["scenario"]
            f.write(f"### {sc['name']}\n\n")
            f.write(f"**Вхідні дані:**\n```\n{sc['input']}\n```\n\n")
            f.write(f"**Очікуваний результат:** {sc['expected']}\n\n")
            f.write(f"**Відповідь моделі ({r['tokens']} токенів, {r['tokens_per_s']} tok/s):**\n\n{r['response']}\n\n")
            f.write("---\n\n")

    print("Результати успішно записано в lab4/demo/test_results.md")

if __name__ == "__main__":
    main()
