import { TeacherLessonContent } from './TeacherLessonContent';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { Occurrence } from './types';
import { addDays, sameDay, columnIndexOfIsoDate, isoDate } from './lib';
import type { AvailabilityWindows } from '../availability/types';
import { toMinutes } from '../availability/grid';
import { layoutColumn, endTime, mskNowMinutes } from './layout';
import { MissedMark } from './StatusPill';

/** Высота часа как в Google Calendar. */
const DEFAULT_ROW_H = 48;
/** Сетка — полные сутки 00:00–24:00 (24 строки), листается внутри .cal-grid-wrap. */
const HOUR_START = 0;
const HOUR_END = 23;              // последний час-строка (включительно)
/** Если сегодня нет в видимой неделе — открываем сетку на начале рабочего дня. */
const DEFAULT_SCROLL_HOUR = 8;
const N_ROWS = HOUR_END - HOUR_START + 1;
const DAY_SHORT = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];
/** Минимальная ширина одной дорожки: день с N пересечениями получает ширину
 *  N×LANE_W (день без плотности растягивается по свободному месту через 1fr),
 *  сетка при переполнении листается по горизонтали — блоки остаются читаемыми. */
const LANE_W = 96;

/** Граница рабочего окна в px БЕЗ зажима по HOUR_END: окно до 22:00 доходит до низа сетки. */
function windowPx(time: string, rowHeight: number): number {
  return ((toMinutes(time) - HOUR_START * 60) / 60) * rowHeight;
}

/** Недельная time-grid (десктоп). Столбец дня = по occ.date, не по монотонной ссылке на report.day. */
export function WeekGrid({
  showReport = false,
  lessonCards = false,
  monday,
  occurrences,
  today,
  onSelect,
  resolveColor,
  availability,
}: {
  showReport?: boolean;
  lessonCards?: boolean;
  monday: Date;
  occurrences: Occurrence[];
  today: Date;
  onSelect: (occ: Occurrence, e: React.MouseEvent | React.KeyboardEvent) => void;
  resolveColor: (occ: Occurrence) => string;
  /** График работы: не null — колонки «закрыты», рабочие окна подсвечены. */
  availability?: AvailabilityWindows;
}) {
  const cols = Array.from({ length: 7 }, (_, c) => {
    const date = addDays(monday, c);
    return { c, date, isToday: sameDay(date, today) };
  });

  const byCol: Occurrence[][] = Array.from({ length: 7 }, () => []);
  for (const occ of occurrences) {
    if (!occ.time) continue;
    byCol[columnIndexOfIsoDate(occ.date)].push(occ);
  }

  const wrapRef = useRef<HTMLDivElement | null>(null);
  const [dayWidth, setDayWidth] = useState(0);
  useLayoutEffect(() => {
    const wrap = wrapRef.current;
    if (!lessonCards || !wrap) return;
    const measure = () => setDayWidth((wrap.clientWidth - 56) / 7);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(wrap);
    return () => observer.disconnect();
  }, [lessonCards]);

  // Оцениваем дорожки до масштабирования, чтобы учесть и частичные пересечения.
  const narrow = lessonCards && dayWidth < 100;
  const rowHeight = lessonCards ? Math.max(48, ...byCol.flatMap(day =>
    layoutColumn(day, N_ROWS * 60, 60).map(({ occ, lanes }) => {
      const count = day.filter(other => other.time === occ.time).length;
      const rows = narrow ? lanes : dayWidth / lanes < 116 ? count : 1;
      const compact = dayWidth * rows / lanes < 116;
      return Math.ceil((compact ? 66 : 46) * rows * 60 / (occ.durationMinutes || 60));
    })
  )) : DEFAULT_ROW_H;
  const bodyHeight = N_ROWS * rowHeight;
  const laidByCol = byCol.map(day => {
    const laid = layoutColumn(day, bodyHeight, rowHeight, HOUR_START * 60);
    // На телефоне пересекающиеся уроки занимают всю ширину дня.
    if (narrow) {
      const stacked = [];
      for (let i = 0; i < laid.length;) {
        const start = laid[i].top;
        let end = start + laid[i].height;
        let j = i + 1;
        while (j < laid.length && laid[j].top < end) {
          end = Math.max(end, laid[j].top + laid[j].height);
          j++;
        }
        const step = (end - start + 4) / (j - i);
        for (let k = i; k < j; k++) {
          stacked.push({ ...laid[k], top: start + (k - i) * step, height: step - 4,
            lane: 0, lanes: 1, span: 1 });
        }
        i = j;
      }
      return stacked;
    }
    return laid.map(item => {
      if (!lessonCards || dayWidth / item.lanes >= 116) return { ...item, span: 1 };
      const peers = laid.filter(other => other.occ.time === item.occ.time);
      // Складываем только соседние дорожки одного старта в пределах кратчайшего урока.
      const first = peers[0].lane;
      if (peers.length < 2 || !peers.every((peer, i) => peer.lane === first + i)) {
        return { ...item, span: 1 };
      }
      const step = (Math.min(...peers.map(peer => peer.height)) + 4) / peers.length;
      return { ...item, top: item.top + peers.indexOf(item) * step, height: step - 4,
        lane: first, span: peers.length };
    });
  });
  const gridTemplate = lessonCards ? 'var(--week-gutter, 56px) repeat(7, minmax(0, 1fr))'
    : '56px ' + laidByCol.map(day => `minmax(${Math.max(1, ...day.map(l => l.lanes)) * LANE_W}px, 1fr)`).join(' ');

  // Линия «сейчас»: тик раз в минуту; рисуется только в колонке сегодняшнего
  // дня видимой недели. Сетка суточная, поэтому всегда попадает в диапазон.
  const [nowMin, setNowMin] = useState(() => mskNowMinutes());
  useEffect(() => {
    const t = setInterval(() => setNowMin(mskNowMinutes()), 60_000);
    return () => clearInterval(t);
  }, []);
  const nowTop = ((nowMin - HOUR_START * 60) / 60) * rowHeight;

  // Автопрокрутка при открытии и смене недели: сегодня в неделе → «сейчас» по
  // центру, иначе 08:00. Крутим сам контейнер через scrollTop, а не
  // scrollIntoView — тот прокручивал бы ещё и всю страницу. Текущее время
  // берём напрямую в эффекте, а не из state, чтобы минутный тик не дёргал
  // прокрутку пользователя (эффект зависит только от недели).

  const headRef = useRef<HTMLDivElement | null>(null);
  const hasToday = cols.some((col) => col.isToday);
  const weekKey = monday.getTime();
  useLayoutEffect(() => {
    const wrap = wrapRef.current;
    if (!wrap) return;
    const headH = headRef.current?.offsetHeight ?? 0;
    if (hasToday) {
      const y = ((mskNowMinutes() - HOUR_START * 60) / 60) * rowHeight;
      // Шапка залипает сверху и закрывает headH пикселей вьюпорта, поэтому
      // центр видимой области тела сетки смещён на headH/2.
      wrap.scrollTop = y + headH / 2 - wrap.clientHeight / 2;
    } else {
      wrap.scrollTop = (DEFAULT_SCROLL_HOUR - HOUR_START) * rowHeight;
    }
  }, [weekKey, hasToday, rowHeight]);

  return (
    <div className={lessonCards ? 'cal-grid-wrap teacher-week' : 'cal-grid-wrap'} ref={wrapRef}>
      <div className="cal-grid-head" ref={headRef} style={{ gridTemplateColumns: gridTemplate }}>
        <div className="cal-col-head cal-corner" />
        {cols.map(({ c, date, isToday }) => (
          <div key={c} className={`cal-col-head${isToday ? ' today' : ''}`}>
            <div className="cal-col-day">{DAY_SHORT[c]}</div>
            {/* Даты недели строятся в UTC (см. lib.addDays) — берём UTC-число. */}
            <div className="cal-col-date">{date.getUTCDate()}</div>
          </div>
        ))}
      </div>

      <div className="cal-grid-body" style={{ ['--row-h' as any]: `${rowHeight}px`, gridTemplateColumns: gridTemplate }}>
        <div className="cal-gutter" style={{ height: bodyHeight }}>
          {/* Подпись стоит на линии начала часа; у 00:00 линии нет — подпись скрыта. */}
          {Array.from({ length: N_ROWS - 1 }, (_, i) => (
            <div key={i} className="cal-hour-label" style={{ top: (i + 1) * rowHeight }}>
              {String(HOUR_START + i + 1).padStart(2, '0')}:00
            </div>
          ))}
        </div>

        {cols.map(({ c, date, isToday }) => (
          <div
            key={c}
            className={`cal-col${isToday ? ' today' : ''}${availability ? ' has-availability' : ''}`}
            style={{ height: bodyHeight }}
          >
            {/* Рабочие окна — до блоков уроков, чтобы уроки были поверх. */}
            {availability && (availability[isoDate(date)] ?? []).map(([start, end], i) => {
              const top = windowPx(start, rowHeight);
              return (
                <div
                  key={`av-${i}`}
                  className="cal-avail"
                  style={{ top, height: windowPx(end, rowHeight) - top, ['--avail-top' as any]: `${top}px` }}
                  aria-hidden
                />
              );
            })}
            {laidByCol[c].map(({ occ, key, top, height, lane, lanes, span }) => (
              <div
                key={key}
                className={`lb${lessonCards && dayWidth * span / lanes < 116 ? ' week-compact' : ''}${occ.reportWaiting ? ' missed' : occ.status === 'overdue' ? ' overdue' : ''}${occ.status === 'done' ? ' done' : ''}${occ.status === 'cancelled' ? ' cancelled' : ''}${occ.isExtra || occ.extraLessonId ? ' makeup' : ''}`}
                style={{
                  top,
                  height,
                  left: `calc(${(lane / lanes) * 100}% + 2px)`,
                  width: `calc(${100 * span / lanes}% - 5px)`,
                  right: 'auto',
                  ['--subject-color' as any]: resolveColor(occ),
                }}
                onClick={(e) => onSelect(occ, e)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => { if (e.key === 'Enter') onSelect(occ, e); }}
                title={lessonCards ? [occ.groupDisplay, occ.label, occ.time + '–' + endTime(occ.time!, occ.durationMinutes ?? 60)].join(' · ') : occ.reportWaiting || occ.status === 'moved' || occ.status === 'cancelled' ? occ.label : undefined}
              >
                {occ.reportWaiting ? <MissedMark /> : occ.movedFrom && <span className="cal-moved" title={`Перенесён с ${occ.movedFrom}`} aria-label="перенесён">↪</span>}
                {lessonCards ? (
                  <TeacherLessonContent occ={occ} showReport={showReport} />
                ) : (
                  <>
                    {/* Диапазон времени показываем, когда блок достаточно широкий
                        (≤2 дорожек); в плотных кластерах — только начало, иначе не влезет. */}
                    <div className="lb-time">
                      {lanes <= 2 ? `${occ.time}–${endTime(occ.time!, occ.durationMinutes ?? 60)}` : occ.time}
                    </div>
                    <div className="lb-title">{occ.groupDisplay}</div>
                    <div className="lb-meta">
                      {occ.reportWaiting || occ.status === 'moved' || occ.status === 'cancelled'
                        ? occ.label
                        : occ.isGroup ? `${occ.students.length} уч.` : occ.teacher}
                    </div>
                  </>
                )}
              </div>
            ))}

            {isToday && (
              <div className="cal-now-line" style={{ top: nowTop }} aria-hidden>
                <span className="cal-now-dot" />
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
