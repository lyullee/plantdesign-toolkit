# Module directory

The complete visible parameter reference is in the [README](../README.md#complete-module-input-and-output-reference). Machine-readable contracts and full outputs: [module_api.json](module_api.json).

| Method | Purpose / model |
|---|---|
| `units.convert` | 단위변환 — 같은 차원의 단위변환; 게이지압은 기준 대기압 필요 |
| `balance.mix` | 질량기준 혼합 — 비반응 정상 혼합; streams=[{name,mass_flow,composition}] |
| `balance.split` | 질량기준 분할 — splits=[{name,fraction}]; 성분 선택성이 없는 분할 |
| `balance.reaction` | 전환율 기준 단일 반응 — 반응물 계수 음수·생성물 양수; 분자량 기준 질량수지 검사 |
| `thermal.duty` | 현열·잠열 부하 — 제공된 평균 비열·잠열 기반; 양의 부하는 열 투입 |
| `thermal.circulation` | 폐회로 순환계 열수지 — 일정 물성 액체 폐회로, 축동력 전량 소산·모터손실 외기 방출의 등가 모델 |
| `hydraulics.pipe` | 배관 압력손실 — volume_flow/mass_flow 중 하나 필수; 정상 단상 비압축성 Newtonian 유체; 천이영역 제외 |
| `pump.size` | 펌프 양정·동력 — 지정 효율의 예비 선정; NPSH는 흡입 플랜지 정압 기준 |
| `tank.size` | 수직 원통 탱크 용량 — 직접 요구체적 또는 유량*저장시간 입력; 원통부 용량 |
| `thermal.exchanger` | 열교환기 LMTD 기본설계 — 지정 열부하·온도·유효 U 사용; 단상 기본설계 |
| `utilities.demand` | 유틸리티 소요량 — 가열부하가 있으면 스팀 엔탈피 차이, 냉각부하가 있으면 냉각수 비열·온도상승 필수 |
| `cost.equipment` | 장치 구매비·보정 — 사용자 제공 기준비용·지수; 통화 변경은 환율 필수, 날짜 변경은 비용지수 필수 |
| `cost.capex` | 설치비·총투자비 — 설치계수에 구매비 포함; 간접비·OSBL·예비비 별도 집계 |
| `cost.opex` | 운영비·단위 제조원가 — items=[{name,category,annual_quantity,quantity_unit,unit_price,currency?}] |
| `phase.flash` | 지정 K값 기액 플래시 — Rachford-Rice·2상/단일상 판정; K≈1에서는 기화율 미결정 반환 |
| `batch.capacity` | 배치 사이클·생산능력 — 독립 병렬 용기·순차 레시피·완성 배치 기준 |
| `gas.compressor` | 이상기체 다단 압축기 — 일정 cp·gamma, 동일 단별 압력비, 완전 중간냉각 선택 |
| `gas.blower` | 저압 송풍기 — ΔP/P<=0.1, 입구 실제 체적유량 |
| `valve.liquid` | 비초크 액체 조절밸브 — 난류·비초크·Fp=1; FL 제공, 플래싱/초크는 거부 |
| `thermal.phase_change` | 응축기·리보일러·증발기 — mass_flow 또는 molar_flow+molecular_weight; 상변화측 등온 |
| `mixing.power` | 교반 동력·토크 — 단일 임펠러, Re<=10 또는 Re>=10000; 제공된 계수 |
| `distillation.binary` | 이성분 증류 단수·환류비 — 이상계·일정 상대휘발도·포화액 feed(q=1), McCabe-Thiele 단수 |
| `column.hydraulics` | 트레이·충전탑 예비 수력학 — 제공된 용량계수·압력손실 성능자료; 상세 내부구조 검토는 별도 |
| `separation.stages` | 흡수·스트리핑·추출 평형단 — Kremser, 선형 평형·신선 상대상·희석 용질<=0.1 |
| `separation.packed_height` | HTU/NTU 충전높이 — 선형 구동력 변화·제공된 총괄 HTU |
| `solids.handling` | 분체 저장·벨트 이송 — 벌크용량·수평/상향 벨트 예비 용량·동력 |
| `solids.screen` | 분급 회수율·물질수지 — 미립/조립 2성분군, 제공된 회수율 |
| `solids.grind` | Bond 분쇄 동력 — 시험 일지수와 80% 통과입도, 원식 입도 um |
| `solids.settling` | Stokes 침강·면적 — 희석 구형 입자 Re_p<=0.1 |
| `solids.centrifuge` | Sigma 원심분리 용량 — 제공된 등가 Sigma 면적·효율, Stokes 입자 |
| `solids.filter` | 정압 케이크 여과 — 비압축성 케이크, 초기 케이크 0; 면적 또는 시간 산정 |
| `solids.cyclone` | Lapple 사이클론 예비 성능 — 제공된 유효 회전수·손실계수, 단일 입경 효율 |
| `solids.dryer` | 건조기 수지·열부하·면적 — 습량기준 수분·수분수지 공기량; 제공 건조속도로 면적 산정 |
| `economics.project` | 현금흐름·NPV·IRR·회수기간 — 연말 현금흐름·정액 감가상각·제공 세율·균등 원리금; 비전형 현금흐름 IRR 미선택 |
| `economics.sensitivity` | 시나리오·민감도·손익분기 — OAT 절대 시나리오, project NPV 기준 비교; 확률분석 별도 |
| `materials.select` | 재질·균일 부식 검토 — 제공된 매질·온도·농도·부식률 데이터 범위 내 선별 |
| `controls.review` | 계기·제어루프·알람·인터록 초안 — 제공된 태그·범위·설정값·동작의 일관성 검토, 독립 단순 루프 |
| `thermal.pinch` | 핀치·복합곡선·최소 유틸리티 — 일정 CP 현열 스트림 열 캐스케이드 |
| `process.routes` | 공정경로·입지 대안·Pareto 비교 — 지정 대안·제약·정규화 가중 점수 |
| `vessel.preliminary` | 내압 용기 동체·헤드·중량 예비 계산 — 원통·2:1 타원 헤드; 코드 인증 아님 |
| `reactor.ideal` | 등온 CSTR·PFR·배치 반응기 — 일정 밀도·단일 power-law 반응 |
| `separator.gravity` | 기액·액액 중력 분리조 — 지정 액적/계수·비포밍 예비 설계 |
| `separation.adsorption` | 흡착 작업용량·베드 — 단일 성분 Langmuir·지정 이용률 |
| `separation.membrane` | 막분리 투과량·면적·물질수지 — 지정 투과도·배제율 일정 |
| `separation.ion_exchange` | 이온교환 수지·재생량 — 지정 등가 작업용량 |
| `separation.crystallization` | 결정화·침전 평형 수지 — 무수 결정·용매 증발·평형 용해도 |
| `design.optimize` | 제약조건 단일변수 설계 탐색 — 2~200점 유계 격자 탐색; 연속 최적성 보장 없음 |
| `economics.uncertainty` | 경제성 Monte Carlo 불확실성 — 독립 일양·삼각 분포, 2000회 이하 |
| `safety.hazop_fmea` | HAZOP·FMEA·조치 검토 기록 — 사용자 위험 기록·담당·종결 근거; 자동 안전 승인 아님 |
| `safety.relief` | 단상 방출 오리피스 예비 면적 — 기체/비압축성 액체; 인증 용량·규격 적합 판정 아님 |
| `environment.inventory` | 온실가스·폐수·폐기물·용수 부하 — 명시 경계·출처별 활동량; 전과정 LCA·허가 판정 별도 |
| `layout.review` | 2D 배치·이격·배관거리 검토 — 제공 설치 경계·이격 근거; 3D·법규 자동 판단 아님 |
| `properties.interpolate` | 온도별 사용자 물성 보간 — 구간 선형 보간·범위 외 거부 |
| `pump.operating_point` | 제조사 곡선·시스템 운전점 — 단조 Q-H 곡선 구간 보간·범위 내 교점 |
| `utilities.inventory` | 전력·스팀·질소·공기 등 집계 — 유틸리티·차원별 소요량 합산 |
| `hydraulics.economic` | 경제 관경 대안 비교 — 동일 유량 후보 설치비+압손 전력비 |
| `assessment.process` | 공정 연계 경제성·환경성 종합 평가 — 명시 견적·단가·처분·배출계수·경계; 가정 예비 평가 |
| `balance.recycle` | 전환·회수·퍼지 재순환 수지 — 단일 반응물 선형 정상 재순환 고정점 |
| `environment.treatment` | 대기·폐수·폐기물 처리단계 부하 비교 — 제공 물질별 제거율·직렬 처리 단계; 제거=소멸 아님 |
| `environment.receiving_water` | 방류 수질·열오염 완전혼합 수지 — 단순 완전혼합·열부하; 방류 허가 모델 아님 |
| `environment.noise` | 복수 음원 예비 소음 합산 — 독립 점음원 자유음장·지정 감쇠; 법적 적합 판정 별도 |
| `environment.impacts` | 인벤토리 영향범주 특성화 — 사용자 방법/연도별 특성화계수·범주별 합산; LCA 인증 아님 |
| `thermal.pinch_segmented` | 잠열·구간 CP 핀치 분석 — 구간별 CP·등온 잠열 이벤트 캐스케이드; 열교환망 상세 합성 별도 |
| `thermal.exchanger_rating` | 오염저항·ε-NTU 출구온도 성능평가 — 향류/병류 일정 CP 두 유체; 출구 온도·부하·엔트로피 |
| `reactor.nonisothermal` | 비등온 PFR·배치 반응·냉각 연성 — 단일 power-law·Arrhenius·일정 밀도/CP·적응 RK4; 강성 다중반응 제외 |
| `design.multivariable` | 다변수 제약 조합 탐색 — 1~4변수·2500개 유한 조합 내 최선; 연속 전역 최적성 보장 없음 |
| `assessment.risk` | 상관 단가·배출계수 경제환경 불확실성 — 고정 공정량·Gaussian copula·일양/삼각 분포; 20~500표본 |
