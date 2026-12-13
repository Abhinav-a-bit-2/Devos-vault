/**
 * Which section to show after the project switcher changes scope.
 * Picking a project opens its home. Going back to the whole vault keeps the
 * current section, except the project home, which has nothing to show without
 * a project: that one moves to the Library, the page a fresh load starts on.
 */
export function viewAfterProjectChange(view: string, projectId: string): string {
  if (projectId) return 'project';
  return view === 'project' ? 'library' : view;
}
