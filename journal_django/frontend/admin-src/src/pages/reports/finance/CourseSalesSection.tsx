import { Link } from 'react-router-dom';
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { CourseSales } from '../../../lib/shared-types';
import { fmtDate, fmtRub } from '../../../lib/format';
import { KpiCard } from '../../dashboard/KpiCard';
import { AXIS_TICK, fmtMonthFull, fmtMonthTick } from './chartFormat';

const axisAmount = new Intl.NumberFormat('ru-RU', { notation: 'compact', maximumFractionDigits: 2 });

export function CourseSalesSection({ data }: { data: CourseSales }) {
  return (
    <div className="finance-overview">
      <div className="finance-overview__totals">
        <KpiCard label="СН · Новые продажи" value={fmtRub(data.sn.amount)} detail={`Платежей: ${data.sn.count}`} />
        <KpiCard label="СП · Продления" value={fmtRub(data.sp.amount)} detail={`Платежей: ${data.sp.count}`} />
      </div>
      <section className="chart-card finance-overview__chart" aria-labelledby="course-sales-title">
        <h2 id="course-sales-title" className="chart-card__title">СН/СП по месяцам</h2>
        <ResponsiveContainer width="100%" height={260}>
          <BarChart data={data.monthly} margin={{ top: 8, right: 0, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--line)" />
            <XAxis dataKey="month" tickFormatter={fmtMonthTick} tick={AXIS_TICK} tickLine={false} minTickGap={24} />
            <YAxis tickFormatter={(amount: number) => axisAmount.format(amount)} tick={AXIS_TICK} tickLine={false} axisLine={false} width={68} />
            <Tooltip
              labelFormatter={(month) => fmtMonthFull(String(month))}
              formatter={(amount) => fmtRub(Number(amount))}
              contentStyle={{ background: 'var(--bg2)', borderColor: 'var(--line)', color: 'var(--text)' }}
              itemStyle={{ color: 'var(--text)' }}
              cursor={{ fill: 'var(--bg3)' }}
            />
            <Legend />
            <Bar dataKey="sp" name="СП" stackId="sales" fill="var(--text)" maxBarSize={48} isAnimationActive={false} />
            <Bar dataKey="sn" name="СН" stackId="sales" fill="var(--text3)" maxBarSize={48} isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
        {data.review.length > 0 && (
          <details>
            <summary>Оплаты на проверку ({data.review.length})</summary>
            <ul>
              {data.review.map((payment) => (
                <li key={payment.id}>
                  <Link to={`/admin/students/${payment.student_id}`}>{payment.student_name}</Link>
                  {' · '}{fmtDate(payment.date)}{' · '}{fmtRub(payment.amount)}
                  {' · '}Оплата №{payment.id}
                  {payment.course && ` · ${payment.course}`}
                  {' · '}{payment.prior_unlinked_id
                    ? `Ранее была оплата №${payment.prior_unlinked_id} без курса`
                    : 'Курс не указан'}
                </li>
              ))}
            </ul>
          </details>
        )}
      </section>
    </div>
  );
}
