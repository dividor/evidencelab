import React from 'react';
import { briefPath } from '../../brief/briefPath';

export function SavedBriefLink({ id, title }: { id: string; title: string }) {
  return <a href={briefPath(id)} target="_blank" rel="noopener noreferrer" onClick={event => event.stopPropagation()}>
    {title}
  </a>;
}
