import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { EmptyLibraryIcon } from '../knowledge/knowledgeIcons';
import { ClampText } from '../ui/ClampText';
import { EmptyState } from '../ui/EmptyState';
import type { CourseDetail, CourseSummary, Lesson } from './catalog';
import './catalog.css';

const lessonsFormat = new Intl.PluralRules('ru');

function lessonCount(count: number) {
  const category = lessonsFormat.select(count);
  return count + ' ' + (category === 'one' ? 'урок' : category === 'few' ? 'урока' : 'уроков');
}

export function CourseTile({ course, base, controls }: {
  course: CourseSummary;
  base: string;
  controls?: ReactNode;
}) {
  return (
    <article className="methodics-course">
      <div className="methodics-course__content">
        <div className="methodics-course__summary">
          <h2><Link className="methodics-course__link" to={base + '/' + course.slug}>{course.title}</Link></h2>
          {course.description && <ClampText text={course.description} className="methodics-course__description" />}
        </div>
        <span className="methodics-course__counts">{lessonCount(course.lessons_count)} · {course.ready_count} готово</span>
      </div>
      {controls && <div className="methodics-controls">{controls}</div>}
    </article>
  );
}

export function LessonCard({ courseSlug, lesson, number, controls }: {
  courseSlug: string;
  lesson: Lesson;
  number: number;
  controls?: ReactNode;
}) {
  const resourcePath = courseSlug + '/' + lesson.slug;
  return (
    <article className={'methodics-lesson' + (lesson.has_presentation ? '' : ' methodics-lesson--pending')}>
      <span className="methodics-lesson__number" aria-label={'Урок ' + number}>{number}</span>
      <div className="methodics-lesson__summary">
        <h3>{lesson.title}</h3>
        {lesson.description && <p>{lesson.description}</p>}
      </div>
      <div className="methodics-lesson__actions">
        {lesson.has_presentation ? (
          <>
            <a className="methodics-link methodics-link--primary" href={'/materials/presentation/' + resourcePath}
              target="_blank" rel="noopener noreferrer">
              Открыть урок
            </a>
            {lesson.has_guide && <a className="methodics-link" href={'/materials/guide/' + resourcePath}
              target="_blank" rel="noopener noreferrer">
              Для преподавателя
            </a>}
          </>
        ) : <span className="methodics-lesson__status">Готовится</span>}
      </div>
      {controls && <div className="methodics-controls">{controls}</div>}
    </article>
  );
}

type ListControl<T> = (items: T[], className: string, render: (item: T, index: number, controls?: ReactNode) => ReactNode) => ReactNode;

export function CatalogContent({ base, course, courses, courseList, lessonList }: {
  base: string;
  course?: CourseDetail;
  courses?: CourseSummary[];
  courseList?: ListControl<CourseSummary>;
  lessonList?: ListControl<Lesson>;
}) {
  if (course) {
    const render = (lesson: Lesson, index: number, controls?: ReactNode) => (
      <LessonCard courseSlug={course.slug} lesson={lesson} number={index + 1} controls={controls} />
    );
    return (
      <>
        {course.description && <p className="methodics-description">{course.description}</p>}
        {course.lessons.length === 0 ? (
          <EmptyState icon={<EmptyLibraryIcon />}>Уроков пока нет</EmptyState>
        ) : (
          <section aria-labelledby="methodics-lessons">
            <h2 id="methodics-lessons" className="methodics-list-title">Уроки</h2>
            {lessonList ? lessonList(course.lessons, 'methodics-lessons', render) : (
              <ol className="methodics-lessons">
                {course.lessons.map((lesson, index) => <li key={lesson.id}>{render(lesson, index)}</li>)}
              </ol>
            )}
          </section>
        )}
      </>
    );
  }
  if (!courses?.length) return <EmptyState icon={<EmptyLibraryIcon />}>Курсов пока нет</EmptyState>;

  const render = (item: CourseSummary, _index: number, controls?: ReactNode) => (
    <CourseTile course={item} base={base} controls={controls} />
  );
  return courseList ? courseList(courses, 'methodics-courses', render) : (
    <ul className="methodics-courses">
      {courses.map((item, index) => <li key={item.id}>{render(item, index)}</li>)}
    </ul>
  );
}

export function CatalogError({ missing, retry }: { missing: boolean; retry: () => void }) {
  return (
    <EmptyState icon={<EmptyLibraryIcon />} hint={missing ? undefined : (
      <button type="button" className="methodics-link" onClick={retry}>Повторить</button>
    )}>
      {missing ? 'Курс не найден' : 'Не удалось загрузить материалы'}
    </EmptyState>
  );
}
