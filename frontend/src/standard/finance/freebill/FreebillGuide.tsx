import React from 'react'
import { FreebillDialog } from './FreebillDialog'
import './freebillGuide.css'

export type FreebillGuide = 'concept' | 'layers'

type ConceptDocSection = {
  title: string
  paragraphs?: readonly string[]
  items?: readonly string[]
}

const FREEBILL_DATA_LAYER_DOC = [
  {
    title: '外部原始层',
    description: '用户手动导出的压缩包、邮件附件、验证码、解压密码和原始 xls/csv/xlsx 文件。',
    note: '只归档和记录来源元信息，不改文件内容。',
  },
  {
    title: '文件整理层',
    description: '整理到 m2402账单计算 这类目录中的标准化文件集合。',
    note: '可以解压、改目录、统一命名、转换文件格式，但不改业务含义。',
  },
  {
    title: '规范导入层',
    description: '程序把微信、支付宝、建行等来源对齐字段后写入数据库的结构化原始账单。',
    note: '保留导入时的收支、分类、商品、交易对方、来源文件和去重 key。',
  },
  {
    title: '解释规则层',
    description: '按当前前端和用户口径，把结构化账单解释成收支、类型等派生结果。',
    note: '例如不计收支重算成收入/支出或中立收支，余额宝内部流转归流水，信用借还归借贷，这类规则应可调整并可按版本重算。',
  },
] as const
const FREEBILL_CONCEPT_DOC: readonly ConceptDocSection[] = [
  {
    title: '定位',
    paragraphs: [
      'Freebill 不是手动记账工具，而是把支付宝、微信、银行卡等平台导出的真实流水导入系统，自动做分类、统计和查询。',
      '它不追求绝对精确，但要足够还原主要资金流向，让人能看清消费、借贷、理财和账户流转的真实规模。',
    ],
  },
  {
    title: '特色优势',
    items: [
      '解放双手：机器已经记录了绝大多数交易，用户不应该再逐笔手动记账。',
      '数据自由：把分散在微信、支付宝、银行卡等平台的数据导回本地，打破支付平台的数据孤岛。',
      '本地优先：数据存储在本机 SQLite 中，不需要上传到云端。',
      '统一视角：微信、支付宝、银行卡等资金流可以在同一个视图里分析。',
      '可编程性：底层是结构化数据库，后续可以用 SQL、脚本或规则继续深挖。',
    ],
  },
  {
    title: '处理流水线',
    paragraphs: [
      'Freebill 更像一条本地账单 ETL 流水线：原始账单 -> 字段标准化 -> SQLite 存储 -> 解释规则 -> 可视化分析。',
      '它关注的不是重复记录，而是把已经存在的交易事实整理成能复盘、能调整、能继续加工的数据资产。',
    ],
  },
  {
    title: '导入与去重',
    items: [
      '导出是最大的现实门槛：不同平台流程差异大，有的只能手机操作，有的要等邮件、验证码和解压密码。',
      '系统按交易号、来源、时间、金额、原始序号等信息做去重，同一批数据重复导入也不会重复统计。',
      '京东等缺少稳定批量导出的来源，后续更适合单独通过爬虫或自动化补充。',
    ],
  },
  {
    title: '五大类型',
    items: [
      '常规：日常消费支出、工资收入、普通经营性收支。',
      '借贷：信用卡、借呗、花呗、京东白条、借款和还款；人情往来确认后也可归入。',
      '理财：股票、基金、黄金、余额宝收益、余利宝等投资行为；买入是支出，赎回和收益是收入。',
      '转账：自己不同 App、银行卡、支付平台之间的资金移动，理论上成对出现并整体对冲。',
      '流水：App 内部更细粒度的账户流转，例如支付宝余额和余额宝之间的内部转移。',
    ],
  },
  {
    title: '分类层级',
    paragraphs: [
      '主要分析层级是：类型 -> 收支 -> 分类 -> 交易对方。',
      '支付宝账单本身提供了较好的分类和交易对方信息，叠加五大类型后，能更清楚地看到资金结构。',
    ],
  },
  {
    title: '人工修改',
    items: [
      '任意条目和分组都可以人工修改，适合把装修、借贷、人情往来等场景整理成自己的口径。',
      '人工修改不覆盖原始数据，也不影响判重；系统只在独立 JSON 字典里记录被改过的字段。',
      '查询和统计时，解释规则层会用人工字段覆盖原始字段，从而兼顾原始可追溯和分类可调整。',
    ],
  },
  {
    title: '当前边界',
    items: [
      '自动分类很难完全精确，尤其是平台内部转账、借贷、理财和退款混在一起时。',
      '数据时效性受导出流程限制，现阶段更适合年度或阶段性复盘。',
      '通用化还需要继续打磨导入流程、解释规则、手动批量调整和更多平台采集能力。',
    ],
  },
] as const


export function FreebillGuideDialog({ guide, close }: { guide: FreebillGuide; close: () => void }) {
  if (guide === 'concept') return <FreebillDialog title="Freebill 核心概念" close={close} width={860}
    className="freebill-guide-dialog is-concept">
    <div className="concept-doc">
      {FREEBILL_CONCEPT_DOC.map(section => <section key={section.title} className="concept-doc-section">
        <h3>{section.title}</h3>
        {section.paragraphs?.map(paragraph => <p key={paragraph}>{paragraph}</p>)}
        {section.items?.length ? <ul>{section.items.map(item => <li key={item}>{item}</li>)}</ul> : null}
      </section>)}
    </div>
  </FreebillDialog>

  return <FreebillDialog title="Freebill 数据层级" close={close} width={720} className="freebill-guide-dialog">
    <ol className="data-layer-list">
      {FREEBILL_DATA_LAYER_DOC.map((item, index) => <li key={item.title} className="data-layer-item">
        <span className="data-layer-index">{index + 1}</span>
        <div className="data-layer-copy">
          <strong>{item.title}</strong>
          <p>{item.description}</p>
          <p>{item.note}</p>
        </div>
      </li>)}
    </ol>
    <p className="data-layer-principle">
      原则：导入事实层尽量不被解释规则污染；收支、类型这类解释结果可以物化缓存，但应能按规则版本重算。
    </p>
  </FreebillDialog>
}
