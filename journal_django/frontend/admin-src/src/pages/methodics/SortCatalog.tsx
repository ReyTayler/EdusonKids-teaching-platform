import type { ReactNode } from 'react';
import {
  DndContext, PointerSensor, closestCenter, useSensor, useSensors, type DragEndEvent,
} from '@dnd-kit/core';
import { SortableContext, arrayMove, rectSortingStrategy, useSortable } from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { GripVertical } from 'lucide-react';
import { ActionMenu } from '../../components/ui/ActionMenu';
import { Button } from '../../components/ui/Button';
import type { Course } from '../../components/methodics/catalog';

interface SortProps<T extends Course> {
  items: T[];
  className: string;
  disabled: boolean;
  render: (item: T, index: number, controls: ReactNode) => ReactNode;
  onReorder: (items: number[]) => void;
  onEdit: (item: T) => void;
  onDelete: (item: T) => void;
}

export function SortCatalog<T extends Course>({ items, className, disabled, render, onReorder, onEdit, onDelete }: SortProps<T>) {
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
  );
  const ids = items.map((item) => item.id);

  function onDragEnd({ active, over }: DragEndEvent) {
    if (!over || active.id === over.id) return;
    const from = ids.indexOf(Number(active.id));
    const to = ids.indexOf(Number(over.id));
    if (from >= 0 && to >= 0) onReorder(arrayMove(ids, from, to));
  }

  const ListTag = className === 'methodics-lessons' ? 'ol' : 'ul';
  return (
    <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
      <SortableContext items={ids} strategy={rectSortingStrategy}>
        <ListTag className={className}>
          {items.map((item, index) => (
            <SortableEntry key={item.id} item={item} index={index} disabled={disabled || items.length < 2}
              render={render} onEdit={onEdit} onDelete={onDelete}
              moveUp={index > 0 ? () => onReorder(arrayMove(ids, index, index - 1)) : undefined}
              moveDown={index < items.length - 1 ? () => onReorder(arrayMove(ids, index, index + 1)) : undefined} />
          ))}
        </ListTag>
      </SortableContext>
    </DndContext>
  );
}

function SortableEntry<T extends Course>({ item, index, disabled, render, onEdit, onDelete, moveUp, moveDown }: {
  item: T;
  index: number;
  moveUp?: () => void;
  moveDown?: () => void;
} & Pick<SortProps<T>, 'disabled' | 'render' | 'onEdit' | 'onDelete'>) {
  const { listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } =
    useSortable({ id: item.id, disabled });

  return (
    <li ref={setNodeRef} style={{ transform: CSS.Transform.toString(transform), transition, zIndex: isDragging ? 1 : undefined }}>
      {render(item, index, <>
        {!disabled && <Button variant="ghost" size="sm" className="methodics-drag" ref={setActivatorNodeRef}
          {...listeners} tabIndex={-1} aria-hidden="true" title={'Перетащить: ' + item.title}>
          <GripVertical size={16} aria-hidden="true" />
        </Button>}
        <ActionMenu label={'Действия: ' + item.title} items={[
          { label: 'Изменить', onSelect: () => onEdit(item) },
          ...(!disabled && moveUp ? [{ label: 'Переместить выше', onSelect: moveUp }] : []),
          ...(!disabled && moveDown ? [{ label: 'Переместить ниже', onSelect: moveDown }] : []),
          { label: 'Удалить', danger: true, onSelect: () => onDelete(item) },
        ]} />
      </>)}
    </li>
  );
}
