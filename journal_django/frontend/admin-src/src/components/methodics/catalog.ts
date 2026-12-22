import { useQuery } from '@tanstack/react-query';
import { ApiError, api } from '../../lib/api';

export const METHODICS_API = '/api/admin/methodics';
export const METHODICS_KEY = ['methodics'] as const;
export const METHODICS_TITLE = 'Методические пособия';

type Kind = 'html' | 'pdf';

export interface Course {
  id: number;
  slug: string;
  title: string;
  description: string;
  position: number;
}

export interface CourseSummary extends Course {
  lessons_count: number;
  ready_count: number;
}

export interface Lesson extends Course {
  has_presentation: boolean;
  has_guide: boolean;
  presentation_kind: Kind | null;
  guide_kind: Kind | null;
  presentation_name?: string | null;
  guide_name?: string | null;
}

export interface CourseDetail extends Course {
  lessons: Lesson[];
}

export function useMethodicsCatalog(slug?: string) {
  const coursesQuery = useQuery({
    queryKey: [...METHODICS_KEY, 'courses'],
    queryFn: () => api<CourseSummary[]>('GET', METHODICS_API + '/courses'),
    enabled: !slug,
  });
  const courseQuery = useQuery({
    queryKey: [...METHODICS_KEY, 'course', slug],
    queryFn: () => api<CourseDetail>('GET', METHODICS_API + '/courses/' + slug),
    enabled: !!slug,
    retry: (count, error) => !(error instanceof ApiError && error.status === 404) && count < 2,
  });
  return { coursesQuery, courseQuery, active: slug ? courseQuery : coursesQuery };
}
