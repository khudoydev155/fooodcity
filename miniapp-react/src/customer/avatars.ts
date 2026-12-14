import type { Avatar } from './types';

export const AVATAR_KEY = 'user_avatar_id';

export const AVATARS: Avatar[] = [
  { id: 'm1', icon: 'user', bg: 'linear-gradient(135deg, #A60D12, #6D080B)', label: 'Klassik' },
  { id: 'm2', icon: 'flame', bg: 'linear-gradient(135deg, #D9262C, #D94E1F)', label: 'Olov' },
  { id: 'm3', icon: 'briefcase', bg: 'linear-gradient(135deg, #2C3E50, #161211)', label: 'Biznes' },
  { id: 'm4', icon: 'chef', bg: 'linear-gradient(135deg, #16794B, #0F5132)', label: 'Oshpaz' },
  { id: 'm5', icon: 'code', bg: 'linear-gradient(135deg, #4338CA, #1E1B4B)', label: 'Dasturchi' },
  { id: 'm6', icon: 'coffee', bg: 'linear-gradient(135deg, #7C2D12, #431407)', label: 'Kofe' },
  { id: 'm7', icon: 'music', bg: 'linear-gradient(135deg, #BE185D, #831843)', label: 'Musiqa' },
  { id: 'm8', icon: 'search', bg: 'linear-gradient(135deg, #0F766E, #134E4A)', label: 'Detektiv' },
  { id: 'm9', icon: 'rocket', bg: 'linear-gradient(135deg, #1D4ED8, #1E3A8A)', label: 'Kosmos' },
  { id: 'm10', icon: 'crown', bg: 'linear-gradient(135deg, #D97706, #92400E)', label: 'Qirol' },
  { id: 'f1', icon: 'sparkles', bg: 'linear-gradient(135deg, #E11D48, #9F1239)', label: 'Yulduz' },
  { id: 'f2', icon: 'award', bg: 'linear-gradient(135deg, #0284C7, #075985)', label: 'Lider' },
  { id: 'f3', icon: 'heart', bg: 'linear-gradient(135deg, #DB2777, #831843)', label: 'Sevimli' },
  { id: 'f4', icon: 'palette', bg: 'linear-gradient(135deg, #7C3AED, #4C1D95)', label: 'Ijodkor' },
  { id: 'f5', icon: 'star', bg: 'linear-gradient(135deg, #F59E0B, #B45309)', label: 'Premium' },
  { id: 'f6', icon: 'zap', bg: 'linear-gradient(135deg, #EA580C, #9A3412)', label: 'Tezkor' },
  { id: 'f7', icon: 'compass', bg: 'linear-gradient(135deg, #059669, #065F46)', label: 'Sayohatchi' },
  { id: 'f8', icon: 'graduation', bg: 'linear-gradient(135deg, #6366F1, #312E81)', label: 'Bilimdon' },
  { id: 'f9', icon: 'smile', bg: 'linear-gradient(135deg, #DC2626, #7F1D1D)', label: 'Quvnoq' },
  { id: 'f10', icon: 'shield', bg: 'linear-gradient(135deg, #334155, #0F172A)', label: 'Himoyachi' },
];

export function getSelectedAvatar(): Avatar {
  const id = localStorage.getItem(AVATAR_KEY) || 'm1';
  return AVATARS.find(a => a.id === id) || AVATARS[0];
}

export function saveAvatar(avatarId: string): void {
  localStorage.setItem(AVATAR_KEY, avatarId);
}
