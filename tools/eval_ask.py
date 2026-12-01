"""'과거의 나에게 묻기' 답변 적합성 평가 (실제 모델 호출, 학교 크레딧 사용).

python3 tools/eval_ask.py --dry-run     # 호출 없이 질문 수와 호출 횟수만 확인
python3 tools/eval_ask.py --runs 3      # 질문 10개 × 3번 실제로 묻고 결과를 표로 출력
python3 tools/eval_ask.py --rescore eval_results/ask-....json   # 저장된 결과를 호출 없이 다시 판정

질문과 기대 문장 번호는 ask_eval.json에 있다(11월 17일 시연 일기 demo_diaries_1117.json 기준).
- answer: 질문에 직접 답하는 핵심 문장. 비어 있으면 '답 없음'이 정답이다.
- allowed: 골라도 틀리지 않은 문장(관련은 있지만 핵심은 아닌 문장).
판정
- 맞힘: 고른 문장이 모두 answer/allowed 안에 있고, 핵심 문장(answer)을 모두 골랐다.
- 일부 빠짐: 엉뚱한 문장은 없고 핵심 문장을 일부만 골랐다(예: 세 해에 걸친 답 중 한 해를 놓침).
- 핵심 빠짐: 엉뚱한 문장은 없지만 핵심 문장을 하나도 고르지 않았다(관련 문장만 고름).
- 엉뚱한 문장: answer/allowed 밖의 문장을 하나라도 골랐다(답 없음 질문에 무엇이든 고른 경우 포함).
- 보류: 아무것도 고르지 않았다(답 없음 질문이면 '정확히 보류', 답 있는 질문이면 '놓침').
- 오류: 응답이 검증을 통과하지 못했다(번호 대신 글을 쓰는 등).
결과는 eval_results/ask-날짜.json에 남는다. 이 파일들은 기록용이며 앱은 읽지 않는다.
"""
import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import ask_api  # noqa: E402
import server  # noqa: E402


def verdict(case, picks):
    answer, allowed = set(case['answer']), set(case['answer']) | set(case.get('allowed', []))
    if not picks:
        return '정확히 보류' if not answer else '보류(놓침)'
    if any(p not in allowed for p in picks):
        return '엉뚱한 문장'
    hit = set(picks) & answer
    return '맞힘' if hit == answer else '일부 빠짐' if hit else '핵심 빠짐'


def short(sentence_id):
    """'2024-11-17#3' → '2024#3'"""
    return sentence_id[:4] + '#' + sentence_id.split('#', 1)[1]


def report(cases, rows, runs, credits):
    print('\n| 질문 | 기대 | ' + ' | '.join(f'{r}회차' for r in range(1, runs + 1)) + ' |')
    print('|---|---|' + '---|' * runs)
    for case in cases:
        cells = [r['verdict'] + (' (' + ', '.join(map(short, r['picks'])) + ')' if r['picks'] else '')
                 for r in rows if r['question'] == case['question']]
        expected = ', '.join(map(short, case['answer'])) or '답 없음'
        print(f'| {case["question"]} | {expected} | ' + ' | '.join(cells) + ' |')
    count = lambda name: sum(1 for r in rows if r['verdict'].startswith(name))
    print(f'\n맞힘 {count("맞힘")} · 일부 빠짐 {count("일부 빠짐")} · 핵심 빠짐 {count("핵심 빠짐")} · 엉뚱한 문장 {count("엉뚱한 문장")} · '
          f'정확히 보류 {count("정확히 보류")} · 놓침 {count("보류(놓침)")} · 오류 {count("오류")} (전체 {len(rows)}) · 크레딧 {credits:g}')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--runs', type=int, default=1)
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--rescore', help='저장된 결과 파일을 모델 호출 없이 현재 기준으로 다시 판정')
    args = parser.parse_args()
    cases = json.loads((ROOT / 'ask_eval.json').read_text(encoding='utf-8'))
    if args.rescore:
        saved = json.loads(Path(args.rescore).read_text(encoding='utf-8'))
        by_question = {c['question']: c for c in cases}
        for row in saved['runs']:
            if not row['verdict'].startswith('오류'):
                row['verdict'] = verdict(by_question[row['question']], row['picks'])
        print(f'다시 판정: {args.rescore} (프롬프트 버전 {saved["prompt_version"]}, {saved["model"]})')
        report(cases, saved['runs'], max(r['run'] for r in saved['runs']), saved['credits'])
        return
    diaries = [(d['date'], d['content']) for d in json.loads((ROOT / 'demo_diaries_1117.json').read_text(encoding='utf-8'))]
    numbered = ask_api.number_sentences(diaries)
    print(f'질문 {len(cases)}개 × {args.runs}번 = 모델 호출 {len(cases) * args.runs}번 (프롬프트 버전 {server.ASK_VERSION})')
    if args.dry_run:
        return
    rows, credits = [], 0.0
    for run in range(1, args.runs + 1):
        for case in cases:
            try:
                result = ask_api.ask(case['question'], diaries)
                picks, judged = result['ids'], verdict(case, result['ids'])
                credits += result.get('credits_charged') or 0
            except ValueError as error:
                picks, judged = [], '오류: ' + str(error)
            rows.append({'run': run, 'question': case['question'], 'picks': picks, 'verdict': judged})
            print(f'[{run}] {case["question"]} → {picks or "없음"} · {judged}', flush=True)
            time.sleep(0.5)
    report(cases, rows, args.runs, credits)
    unknown = [p for r in rows for p in r['picks'] if p not in numbered]
    assert not unknown, unknown  # validate_ids already guarantees this
    out = ROOT / 'eval_results'
    out.mkdir(exist_ok=True)
    path = out / f'ask-{datetime.now():%Y%m%d-%H%M}.json'
    path.write_text(json.dumps({'prompt_version': server.ASK_VERSION, 'model': ask_api.MODEL, 'runs': rows,
                                'credits': credits}, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'결과 저장: {path.relative_to(ROOT)}')


if __name__ == '__main__':
    main()
