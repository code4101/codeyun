export interface PartnerSkillStage {
    stageIndex: number;
    label: string;
    text: string;
}

const CHINESE_STAR_NUMBERS: Record<string, number> = {
    零: 0,
    〇: 0,
    一: 1,
    二: 2,
    三: 3,
    四: 4,
    五: 5,
};

const decodeHtmlEntities = (value: string) => {
    if (!value) {
        return '';
    }
    if (typeof document === 'undefined') {
        return value
            .replace(/&nbsp;/g, ' ')
            .replace(/&lt;/g, '<')
            .replace(/&gt;/g, '>')
            .replace(/&amp;/g, '&')
            .replace(/&quot;/g, '"')
            .replace(/&#39;/g, "'");
    }

    const textarea = document.createElement('textarea');
    textarea.innerHTML = value;
    return textarea.value;
};

const normalizeOcrHtmlText = (value: string) => decodeHtmlEntities(
    value
        .replace(/<br\s*\/?>/gi, '\n')
        .replace(/<\/(?:p|div|li)>/gi, '\n')
        .replace(/<[^>]+>/g, '')
)
    .replace(/\r/g, '')
    .replace(/\u00a0/g, ' ')
    .trim();

const extractXianzhouOcrText = (content: string | undefined) => {
    const html = String(content || '');
    const patterns = [
        /<pre\b[^>]*data-codeyun-ocr-text=["']xianzhou-skills["'][^>]*>([\s\S]*?)<\/pre>/i,
        /<h3[^>]*>\s*技能OCR\s*<\/h3>\s*<pre\b[^>]*>([\s\S]*?)<\/pre>/i,
    ];

    for (const pattern of patterns) {
        const match = html.match(pattern);
        if (match?.[1]) {
            return normalizeOcrHtmlText(match[1]);
        }
    }

    const skillTitleIndex = html.lastIndexOf('技能OCR');
    if (skillTitleIndex >= 0) {
        const tailMatch = html.slice(skillTitleIndex).match(/<pre\b[^>]*>([\s\S]*?)<\/pre>/i);
        if (tailMatch?.[1]) {
            return normalizeOcrHtmlText(tailMatch[1]);
        }
    }

    return '';
};

const parseXianzhouSkillName = (ocrText: string) => {
    const match = ocrText.match(/【([^】]+)】/);
    if (!match?.[1]) {
        return '';
    }

    const rawName = match[1].trim();
    return rawName.split(/[·.．]/)[0]?.trim() || rawName;
};

const parseStarToken = (value: string | undefined) => {
    const token = String(value || '').trim();
    if (!token) {
        return null;
    }
    if (/^\d+$/.test(token)) {
        const numeric = Number(token);
        return Number.isFinite(numeric) ? numeric : null;
    }
    return CHINESE_STAR_NUMBERS[token] ?? null;
};

const parseSkillStageHeader = (line: string) => {
    const initialMatch = line.match(/^初始[：:](.*)$/);
    if (initialMatch) {
        return { stageIndex: 0, label: '绝品0星', text: initialMatch[1].trim() };
    }

    const juepinMatch = line.match(/^([1-5一二三四五])星[：:](.*)$/);
    if (juepinMatch) {
        const star = parseStarToken(juepinMatch[1]);
        if (star !== null && star >= 1 && star <= 5) {
            return { stageIndex: star, label: `绝品${star}星`, text: juepinMatch[2].trim() };
        }
    }

    const xianpinMatch = line.match(/^仙(?:品)?([0-5零〇一二三四五])星[：:](.*)$/);
    if (xianpinMatch) {
        const star = parseStarToken(xianpinMatch[1]);
        if (star !== null && star >= 0 && star <= 5) {
            return { stageIndex: 6 + star, label: `仙品${star}星`, text: xianpinMatch[2].trim() };
        }
    }

    const shenpinMatch = line.match(/^神(?:品)?([0-5零〇一二三四五])星[：:](.*)$/);
    if (shenpinMatch) {
        const star = parseStarToken(shenpinMatch[1]);
        if (star !== null && star >= 0 && star <= 5) {
            return { stageIndex: 12 + star, label: `神品${star}星`, text: shenpinMatch[2].trim() };
        }
    }

    if (/^五星后可升至仙品/.test(line)) {
        const text = line.replace(/^五星后可升至仙品[，,]?\s*/, '').trim() || line;
        return { stageIndex: 6, label: '仙品0星', text };
    }

    return null;
};

const joinSkillLines = (lines: string[]) => lines.reduce((result, line) => {
    const text = line.trim();
    if (!text) {
        return result;
    }
    if (!result) {
        return text;
    }
    if (/^\d+[.．]/.test(text)) {
        if (/[：:]$/.test(result)) {
            return `${result}${text}`;
        }
        return `${result}；${text}`;
    }
    if (/^若/.test(text) && !/[；;，,：:]$/.test(result)) {
        return `${result}；${text}`;
    }
    return `${result}${text}`;
}, '');

const shouldSkipOcrLine = (line: string) => (
    !line
    || /^##\s*图/.test(line)
    || line.startsWith('□')
    || line === '仙舟技能'
    || line.startsWith('仙舟基础速度')
);

const parseXianzhouSkillStages = (ocrText: string): PartnerSkillStage[] => {
    if (!ocrText) {
        return [];
    }

    const stages: PartnerSkillStage[] = [];
    let current: { stageIndex: number; label: string; lines: string[] } | null = null;
    const pushCurrent = () => {
        if (!current) {
            return;
        }
        const text = joinSkillLines(current.lines);
        if (text) {
            stages.push({
                stageIndex: current.stageIndex,
                label: current.label,
                text,
            });
        }
    };

    for (const rawLine of ocrText.split('\n')) {
        const line = rawLine.trim();
        if (shouldSkipOcrLine(line)) {
            continue;
        }

        const header = parseSkillStageHeader(line);
        if (header) {
            pushCurrent();
            current = {
                stageIndex: header.stageIndex,
                label: header.label,
                lines: header.text ? [header.text] : [],
            };
            continue;
        }

        if (current && !/^【[^】]+】$/.test(line)) {
            current.lines.push(line);
        }
    }
    pushCurrent();

    const latestByStage = new Map<number, PartnerSkillStage>();
    stages.forEach(stage => latestByStage.set(stage.stageIndex, stage));
    return [...latestByStage.values()].sort((left, right) => left.stageIndex - right.stageIndex);
};

export function readPartnerSkills(content: string | undefined) {
    const ocr = extractXianzhouOcrText(content);
    return { name: parseXianzhouSkillName(ocr), stages: parseXianzhouSkillStages(ocr) };
}
