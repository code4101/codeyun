import { searchFanxiuActivityCards, type FanxiuActivitySearchItem } from '@/api/fanxiu/activityCatalog'
import { getFanxiuDigitDoorCharacterCard, type FanxiuDigitDoorCharacterCard } from '@/api/fanxiu/digitDoor'
import { getFanxiuDoupoTDPartnerCard, type FanxiuDoupoTDPartnerCard } from '@/api/fanxiu/doupo'
import { getFanxiuGongfaCard, type FanxiuGongfaCard } from '@/api/fanxiu/gongfa'
import { getFanxiuItemCard, type FanxiuItemCard } from '@/api/fanxiu/items'
import { getFanxiuLingjieFeatureCard, type FanxiuLingjieFeatureCard } from '@/api/fanxiu/lingjie'
import { normalizeFanxiuRichText } from '../resourceRenderer'

export const resourceLabels = {
  gongfa: '功法', item: '道具', lingjie: '灵界词条', activity: '活动', digitdoor: '数字门角色', doupotd: '斗破角色',
}
export type ResourceType = keyof typeof resourceLabels
export type ResourceCard = FanxiuGongfaCard | FanxiuItemCard | FanxiuLingjieFeatureCard
  | FanxiuActivitySearchItem | FanxiuDigitDoorCharacterCard | FanxiuDoupoTDPartnerCard

export function parseResourceType(value: unknown): ResourceType | null {
  const type = typeof value === 'string' ? value.trim() : ''
  return Object.prototype.hasOwnProperty.call(resourceLabels, type) ? type as ResourceType : null
}

export async function readResourceCard(type: ResourceType, id: string): Promise<ResourceCard> {
  switch (type) {
    case 'gongfa': return (await getFanxiuGongfaCard(id)).card
    case 'item': return (await getFanxiuItemCard(id)).card
    case 'lingjie': return getFanxiuLingjieFeatureCard(id)
    case 'digitdoor': return (await getFanxiuDigitDoorCharacterCard(id)).card
    case 'doupotd': return (await getFanxiuDoupoTDPartnerCard(id)).card
    case 'activity': {
      const { items } = await searchFanxiuActivityCards({ query: id, limit: 1, include_facets: false })
      const matched = items.find(item => String(item.id) === id) ?? items[0]
      if (!matched) throw new Error(`没有找到活动：${id}`)
      return matched
    }
  }
}

export function readResourceDescription(card: ResourceCard) {
  if ('description' in card && card.description) return card.description
  if ('description_preview' in card && card.description_preview) return card.description_preview
  if ('skill_description_rich' in card && card.skill_description_rich) return card.skill_description_rich
  if ('skill_description' in card && card.skill_description) return card.skill_description
  if ('skill_description_plain' in card && card.skill_description_plain) return card.skill_description_plain
  if ('positioning' in card && card.positioning) return card.positioning
  if ('skills' in card) {
    for (const skill of card.skills ?? []) {
      const [description] = readSkillDescriptions(skill)
      if (description) return description
    }
  }
  return ''
}

export function readResourceEffect(card: ResourceCard, description: string) {
  if (!('effect_description' in card)) return ''
  const effect = normalizeFanxiuRichText(card.effect_description || '').trim()
  return effect !== normalizeFanxiuRichText(description).trim() ? effect : ''
}

export function resourceLinkTexts(card: ResourceCard) {
  const description = readResourceDescription(card)
  const texts = [description, readResourceEffect(card, description)]
  if ('show_effect' in card) texts.push(String(card.show_effect || ''))
  if ('optional_gift_rewards' in card) {
    for (const item of card.optional_gift_rewards ?? []) {
      texts.push(String(item.name || ''), String(item.description || ''))
    }
  }
  if ('skills' in card) {
    for (const skill of card.skills ?? []) {
      texts.push(...readSkillDescriptions(skill))
    }
  }
  return texts.map(text => text.trim()).filter(Boolean)
}

function readSkillDescriptions(skill: unknown) {
  if (!skill || typeof skill !== 'object') return []
  const row = skill as Record<string, unknown>
  return [row.describe, row.effect_describe, row.additional_describe].filter(Boolean).map(String)
}
