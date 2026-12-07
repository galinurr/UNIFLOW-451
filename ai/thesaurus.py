"""US15: a small multilingual thesaurus of university concepts.

Each concept groups words of English, Russian and Kazakh that mean the same
or nearly the same thing for a student ("postpone", "extend", "deadline",
"отсрочка", "мерзім" -> DELAY). A query and a text that share a concept are
related even when they share no word, which is what lets a student find the
right form without knowing its official name.

RELATED links say that one concept often leads to another in university
life (a student who wants to *extend a deadline* is often looking for an
academic leave, a retake or a payment plan). They are applied to the query
only, with a lower weight, so direct matches always rank first.

Words are matched by stem (`ai.search.words_match`), so endings do not matter
for words of 4+ letters; list the common stems of a word, not every form.
Edit CONCEPTS to teach the search new words - no other code changes needed.

Careful with short stems: two words match when they share all but the last two
letters (at least 4), so a new word can silently join another concept's words
("access" ~ "acceptance", "final" ~ "finance", "грант" ~ "границей",
"applicant" ~ "application"). After adding words, check which words of the
forms and FAQ texts now map to which concept and drop the ones that collide.
Slang, common typos and Kazakh written in Latin letters are listed on purpose
("академка", "студак", "фикс", "anyqtama").
"""
from .search import normalize, words_match

# id: (label shown to the user, "english words", "russian words", "kazakh words")
CONCEPTS = {
    # ---------------------------------------------------------------- study process (dean's office)
    "delay": ("Postponement / extension",
              "extend extension extended extending postpone postponement postponed delay delayed prolong "
              "prolongation reschedule rescheduled deadline deadlines overdue late later defer deferral",
              "продлить продление продлевать продлен перенос перенести переносить отсрочка отсрочить отложить "
              "срок сроки дедлайн просрочка просрочить просрочил позже попозже задержка задержать опоздал",
              "ұзарту ұзартуға мерзім мерзімі мерзімін кейінге созу қалдыру шегеру кешіктіру кешіктірдім "
              "merzim uzartu"),
    "leave": ("Academic leave / break",
              "leave sabbatical pause break freeze frozen suspend suspension hiatus gap",
              "академ академка академки академку академический академотпуск акадэм акодем отпуск перерыв пауза "
              "паузу заморозить заморозка приостановить приостановка приостановление",
              "демалыс демалысқа демалыстағы үзіліс тоқтату тоқтатылуы тоқтата академиялық уақытша "
              "akadem demalys akademiyalyq"),
    "return": ("Return after academic leave",
               "return returning comeback resume resuming continue back",
               "вернуться возвращение вернуть выход выйти выходить возобновить возобновление продолжить "
               "продолжение приступить",
               "қайту оралу оралуға қайта жалғастыру бастау oralu"),
    "reinstate": ("Reinstatement after expulsion",
                  "reinstate reinstatement reinstated restore restoration readmission readmit",
                  "восстановление восстановиться восстановить восстановят восстановлением",
                  "қалпына келтіру қайта алу"),
    "withdraw": ("Withdrawal / leaving the university",
                 "withdraw withdrawal quit quitting expel expelled expulsion terminate dismissal "
                 "dismissed",
                 "отчисление отчислить отчислен отчислили отчислиться отчисляюсь бросить бросаю забрать",
                 "шығару шығу шығарылды кету кетемін"),
    "transfer": ("Transfer / change of program",
                 "transfer transferring switch change changing major program programme specialty move",
                 "перевод перевестись перевожусь перейти переход сменить смена поменять специальность "
                 "специальности направление",
                 "ауысу ауыстыру ауысқым мамандық мамандықты auysu"),
    # ---------------------------------------------------------------- certificates (Advising Desk)
    "certificate": ("Certificate / proof",
                    "certificate proof confirmation confirm verification verify attest spravka visa",
                    "справка справку справки справочка спрвка справкa подтверждение подтвердить подтверждающий "
                    "гцвп егов енпф пособие пособия виза визы",
                    "анықтама анықтаманы анықтамасы растау растайтын anyqtama anyktama"),
    "id_card": ("Student ID card",
                "badge card pass identity id",
                "студенческий студенческого студенческий билет студак студака студбилет карта карточка пропуск "
                "турникет турникете",
                "студенттік билет билетім карта карточка"),
    "alumni": ("Graduates / archive",
               "alumni graduate graduated graduates graduation archive archival",
               "выпускник выпускники выпускникам выпускница окончил окончила архив архивная архивный",
               "түлек түлектер бітірдім бітірушілер мұрағат мұрағаттық bitirdim"),
    "lost": ("Lost / damaged / replacement",
             "lost lose stolen replacement replace duplicate damaged broken missing",
             "потерял потеряла потеряли утерян утеряна утеря украли украден дубликат повреждена сломана "
             "сломалась сломался испортился",
             "жоғалтты жоғалттым жоғалу ұрланды ұрлап телнұсқа сынды сынып"),
    # ---------------------------------------------------------------- registrar
    "transcript": ("Transcript / grades",
                   "transcript grades grade marks mark gpa record records scores results",
                   "транскрипт выписка оценки оценка оценку оценке баллы успеваемость ведомость диплом диплому",
                   "бағалар баға транскрипт үлгерім transkript"),
    # ---------------------------------------------------------------- military
    "military": ("Military service",
                 "military army conscription conscript draft recruit enlistment enlist deferment",
                 "военкомат военкомата военкомату военный военная армия армию армии призыв призывник призывной "
                 "воинский воинская воинский учет приписное приписка повестка повестку служить",
                 "әскери әскер әскерге әскерден шақыру шақыру қағазы askeri"),
    # ---------------------------------------------------------------- housing
    "housing": ("Dormitory / housing",
                "dormitory dorm dorms housing hostel accommodation room roommate lodging live lives "
                "living stay",
                "общежитие общага общаги общаге общагу общежития общежитии абщежитие обшага обшежитие жилье "
                "жить живу проживать комната комнату комнате проживание заселение заселиться заселить "
                "переселиться переселение выселение сосед соседи иногородний иногородним",
                "жатақхана жатақханаға жатақханада орналасу тұру бөлме бөлмесі jataqhana jatakhana zhatakhana"),
    # ---------------------------------------------------------------- exams (academic affairs)
    "exam_fail": ("Failed exam / retake",
                  "retake resit failed fail failure flunk flunked missed exam exams midterm debt "
                  "summer fx",
                  "пересдача пересдать пересдачу провал провалил завалил завал экзамен экзамены экзамену сессия "
                  "сессию сессии финалка финалку мидтерм долг хвост хвосты фикс фиксом эфикс ретейк ретэйк "
                  "незачет пропустил летний летник семестр",
                  "қайта тапсыру емтихан емтиханды қарыз жазғы сессия құладым құлап emtihan"),
    # ---------------------------------------------------------------- finance
    "fees": ("Tuition fees",
             "tuition fee fees payment payments pay pays paid paying cost price contract money invoice",
             "плата оплата оплатить оплатил оплаты платить заплатить платеж платежка квитанция стоимость цена "
             "контракт контракта деньги тенге каспи kaspi",
             "ақы ақысы ақысын төлем төлеу төледім құны ақша келісімшарт aqy tolem"),
    "installment": ("Payment in installments",
                    "installment installments instalment split parts plan monthly",
                    "рассрочка рассрочку частями части взнос взносы помесячно ежемесячно месяцам",
                    "бөліп бөлшектеп айлап ай сайын"),
    "discount": ("Discount / scholarship",
                 "discount scholarship grant aid financial benefit waiver cheaper reduce reduction orphan "
                 "disabled disability merit",
                 "скидка скидку скидки стипендия стипендию грант гранта льгота льготы материальная материальную "
                 "материальной соцподдержка снижение "
                 "многодетные многодетным многодетная сирота сироте сирот инвалид инвалидов инвалидность "
                 "малообеспеченные малоимущие материальная отличник отличную",
                 "жеңілдік жеңілдігі шәкіртақы грант көп балалы жетім мүгедек әлеуметтік zhenildik"),
    # ---------------------------------------------------------------- admission
    "admission": ("Admission / applicants",
                  "admission admit entrance enroll enrollment enrolment unt freshman",
                  "поступление поступить поступаю поступления абитуриент абитура ент вступительный "
                  "вступительные зачисление бакалавриат магистратура магистратуру докторантура приемная",
                  "түсу түсемін талапкер талапкерге қабылдау ұбт бакалавриат магистратура talapker"),
    # ---------------------------------------------------------------- IT and schedule (no forms yet)
    "it_access": ("Accounts / IT access",
                  "password login blocked wifi internet email mail moodle",
                  "пароль пароля логин аккаунт учетная учетка доступ заблокирован вайфай интернет почта "
                  "почты зайти войти",
                  "құпия сөз құпиясөз аккаунт пошта кіру кіре алмаймын"),
    "schedule": ("Schedule / timetable",
                 "schedule calendar",
                 "расписание расписания график календарь",
                 "кесте кестесі күнтізбе"),
    # ---------------------------------------------------------------- general
    "submit": ("Submitting an application",
               "submit submission hand deliver portal online send",
               "подать подача сдать отправить подавать",
               "тапсыру жіберу"),
    "attachments": ("Required attachments",
                    "attach attachment copy copies required requirements checklist",
                    "приложить копия копии требуется требования перечень",
                    "қоса тіркеу көшірме"),
    "health": ("Medical / health",
               "medical health clinic doctor illness ill sick sickness hospital treatment disease injury surgery",
               "медицинская медицинский болезнь болезни больничный болен заболел заболела болею здоровье врач "
               "клиника больница лечение операция травма",
               "медициналық ауру ауырып ауырдым денсаулық денсаулығыма дәрігер емхана емделу науқас"),
    "family": ("Family reasons",
               "family childcare baby pregnancy pregnant maternity parent parents child",
               "семья семейные семейным обстоятельства ребенок декрет декретный беременность беременна "
               "материнство родители",
               "отбасы отбасылық бала жүктілік ата ана"),
    "identity": ("Identity documents",
                 "passport identity iin",
                 "паспорт удостоверение личности иин",
                 "төлқұжат куәлік жеке"),
}

# concept -> {related concept: weight}. Query-side only, weight < 1.
RELATED = {
    "delay": {"leave": 1.3, "exam_fail": 0.9, "installment": 0.9},
    "leave": {"health": 0.3, "return": 0.3, "family": 0.3},
    "withdraw": {"leave": 0.3, "transfer": 0.3, "reinstate": 0.4},
    "fees": {"installment": 0.8, "discount": 0.8},
    "installment": {"fees": 0.6},
    "discount": {"fees": 0.6},
    "lost": {"id_card": 0.6},
    "id_card": {"lost": 0.2},
    "health": {"leave": 0.5, "certificate": 0.3},
    "family": {"leave": 0.5},
    "military": {"delay": 0.3, "certificate": 0.4},
    "return": {"leave": 0.5},
    "reinstate": {"withdraw": 0.3},
}

# Words whose beginning looks like a concept word but which mean something else:
# they belong to a concept only by an exact match ("за границей" is not "грант").
FALSE_FRIENDS = ("границ", "graduat", "grade", "окончан", "алмас", "passw")
# грант / graduate~grade / окончил / алмасу (exchange)~алмаймын / password~pass

_BUCKETS = {}        # first three letters -> [(term, concept id)]


def _build():
    for cid, (_label, *langs) in CONCEPTS.items():
        for chunk in langs:
            for term in normalize(chunk).split():
                if len(term) > 1:
                    _BUCKETS.setdefault(term[:3], []).append((term, cid))


_build()
_CACHE = {}


def concepts_of(word):
    """Ids of the concepts a (normalized) word belongs to, [] when it has none."""
    word = normalize(word)
    if word in _CACHE:
        return _CACHE[word]
    found = []
    exact_only = word.startswith(FALSE_FRIENDS)
    for term, cid in _BUCKETS.get(word[:3], ()):
        if cid not in found and (word == term if exact_only else words_match(word, term)):
            found.append(cid)
    _CACHE[word] = found
    return found


def concept_label(cid):
    return CONCEPTS[cid][0]


def related_of(cid):
    return RELATED.get(cid, {})
