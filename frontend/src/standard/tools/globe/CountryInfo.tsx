import React, { useState } from 'react'
import { formatChineseCompactNumber } from '@/utils/numberFormat'
import { countryDetails, countryDataSources } from './countryData'
import { EncyclopediaSummary } from './EncyclopediaSummary'
import './countryInfo.css'

const languageNames = new Intl.DisplayNames(['zh-CN'], { type: 'language' })
const currencyNames = new Intl.DisplayNames(['zh-CN'], { type: 'currency' })
const regions: Record<string, string> = {
  Africa: '非洲', Asia: '亚洲', Europe: '欧洲', Oceania: '大洋洲', Antarctica: '南极洲',
  'North America': '北美洲', 'South America': '南美洲', 'Seven seas (open ocean)': '大洋岛屿',
  'Northern Africa': '北非', 'Western Africa': '西非', 'Middle Africa': '中非', 'Eastern Africa': '东非', 'Southern Africa': '南非',
  'Eastern Asia': '东亚', 'South-Eastern Asia': '东南亚', 'Southern Asia': '南亚', 'Central Asia': '中亚', 'Western Asia': '西亚',
  'Northern Europe': '北欧', 'Western Europe': '西欧', 'Southern Europe': '南欧', 'Eastern Europe': '东欧',
  'Northern America': '北美', 'Central America': '中美洲', Caribbean: '加勒比地区',
  'Australia and New Zealand': '澳大利亚与新西兰', Melanesia: '美拉尼西亚', Polynesia: '波利尼西亚', Micronesia: '密克罗尼西亚',
}

export function CountryInfo({ country }: { country: string }) {
  const info = countryDetails[country]
  const [failedFlag, setFailedFlag] = useState('')
  const flagFailed = failedFlag === country
  const location = [...new Set([info?.continent, info?.region].filter((value): value is string => Boolean(value)))]
    .map(value => regions[value] ?? value).join(' · ')
  const languages = Object.entries(info?.languages ?? {}).map(([code, name]) => languageNames.of(code) || name).join('、')
  const currencies = info?.currencies.map(code => `${currencyNames.of(code)}（${code}）`).join('、')
  return <article className="country-info" aria-label="国家与地区介绍">
    <header>
      {info?.code && info.code !== 'AQ' && !flagFailed && <img key={info.code}
        src={`https://flagcdn.com/w160/${info.code.toLowerCase()}.png`} alt={`${country}旗帜`} width={72} height={48}
        onError={() => setFailedFlag(country)} />}
      <div><h2>{country}</h2><p className="english">{info?.englishName}</p></div>
    </header>
    {flagFailed && <p className="muted">旗帜暂时无法加载</p>}
    {info ? <>
      <p className="summary">{info.officialName || country}位于{location}{info.landlocked === null ? '' : info.landlocked ? '，地处内陆' : '，拥有海岸线'}。</p>
      <EncyclopediaSummary title={country} />
      <dl>
        <div><dt>首都 / 行政中心</dt><dd>{info.capital.join('、') || '暂无资料 / 不适用'}</dd></div>
        <div><dt>面积</dt><dd>{info.area !== null ? `${formatChineseCompactNumber(info.area)} 平方公里` : '暂无资料'}</dd></div>
        <div><dt>人口{info.population !== null && <small>（{info.populationYear} 年估计）</small>}</dt>
          <dd>{info.population !== null ? `约 ${formatChineseCompactNumber(info.population)} 人` : '暂无常住人口统计'}</dd></div>
        <div><dt>语言</dt><dd>{languages || '暂无资料 / 不适用'}</dd></div>
        <div><dt>货币</dt><dd>{currencies || '暂无资料 / 不适用'}</dd></div>
      </dl>
      <footer>资料见 <a href={countryDataSources.geography} target="_blank" rel="noopener noreferrer">Natural Earth</a> · <a href={countryDataSources.facts} target="_blank" rel="noopener noreferrer">World Countries</a><br />人口为历史估计值，资料快照日期为 2026-09-26。</footer>
    </> : <p className="muted">暂无该地区的介绍资料。</p>}
  </article>
}
