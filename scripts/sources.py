# -*- coding: utf-8 -*-
"""
source 열 값의 뜻과 "기준 기록" 정의. 정리 스크립트가 "Last.fm(L)" 을 직접 적지 않고 여기를 보게 한다.

  L = Last.fm 에서 받은 스크로블
  B = ListenBrainz 에서 받은 청취 기록 (Last.fm API 가 Pro 전용이 된 2026-12 이후의 수집 경로)
  A = Apple 재생 로그로 채운 행 (보조)
  M = 보관함(전체.xml)의 로컬 파일 재생을 추정해 채운 행 (보조)

L 과 B 는 둘 다 스크로블러가 실시간으로 보낸 기록이라 **기준 기록(baseline)** 으로 같게 다룬다
(가짜 판정 대상, 표기 통일의 정답 표기, Apple 이중 기록 짝짓기의 상대). source 값 자체는 바꾸지 않으므로
어느 행이 어디서 왔는지는 그대로 남는다.
"""

BASELINE_SOURCES = ("L", "B")


def is_baseline(source) -> bool:
    """source 가 비어 있는 옛 행은 Last.fm 행으로 본다."""
    return (source or "L") in BASELINE_SOURCES


def baseline_count(counts) -> int:
    """소스별 개수(dict/Counter/Series)에서 기준 기록 수."""
    return sum(int(counts.get(s, 0)) for s in BASELINE_SOURCES)
