export function Buddy({ active = false }: { active?: boolean }) {
  return (
    <svg
      className={active ? 'buddy active' : 'buddy'}
      viewBox="0 0 340 202"
      aria-hidden="true"
    >
      <defs>
        <radialGradient id="shell" cx=".32" cy=".15" r=".94">
          <stop stopColor="#fff" />
          <stop offset=".57" stopColor="#faffff" />
          <stop offset=".78" stopColor="#e2f7fa" />
          <stop offset=".93" stopColor="#b0dce6" />
          <stop offset="1" stopColor="#97cedb" />
        </radialGradient>
        <linearGradient id="trim" x2=".35" y2="1">
          <stop stopColor="#c1fff3" />
          <stop offset=".22" stopColor="#68f2da" />
          <stop offset=".65" stopColor="#13c3b1" />
          <stop offset="1" stopColor="#078c94" />
        </linearGradient>
        <radialGradient id="glass" r=".82" cx=".27" cy="0">
          <stop stopColor="#477784" />
          <stop offset=".44" stopColor="#224552" />
          <stop offset=".76" stopColor="#10343f" />
          <stop offset="1" stopColor="#145161" />
        </radialGradient>
        <linearGradient id="eye" x2="0" y2="1">
          <stop stopColor="#e0ffff" />
          <stop offset=".4" stopColor="#73ffe1" />
          <stop offset="1" stopColor="#2fe6c9" />
        </linearGradient>
        <filter id="shadow" x="-60%" width="220%" y="-80%" height="260%">
          <feGaussianBlur stdDeviation="6" />
        </filter>
        <filter id="glow" x="-100%" width="300%" y="-100%" height="300%">
          <feGaussianBlur stdDeviation="3" />
        </filter>
        <g id="ear">
          <rect
            x="77"
            y="85"
            width="31"
            height="57"
            rx="15.5"
            fill="url(#trim)"
          />
          <rect
            x="75"
            y="94"
            width="17"
            height="39"
            rx="8.5"
            fill="url(#shell)"
          />
          <path
            d="M85 96v34"
            stroke="#8ddee2"
            strokeWidth="2.5"
            strokeLinecap="round"
          />
          <path
            d="M82 96q3-6 10-7"
            fill="none"
            stroke="#d3fff8"
            strokeWidth="3"
            strokeLinecap="round"
          />
        </g>
        <path
          id="spark"
          d="M0 -12 Q1.5 -1.5 11 0 Q1 2 0 12 Q-1 2 -11 0 Q-2 -2 0 -12"
        />
      </defs>
      <ellipse
        cx="170"
        cy="185"
        rx="54"
        ry="6"
        fill="#399c96"
        opacity=".24"
        filter="url(#shadow)"
      />
      <g className="sound">
        {[0, 1].map((side) => (
          <g key={side} transform={side ? 'translate(340) scale(-1 1)' : ''}>
            {[7, 13, 26, 12, 34, 20, 9].map((h, i) => (
              <rect
                key={i}
                x={6 + i * 9}
                y={111 - h / 2}
                height={h}
                width="4"
                rx="2"
                style={{ animationDelay: -i * 0.15 + 's' }}
              />
            ))}
          </g>
        ))}
      </g>
      <g className="floating">
        <use
          href="#spark"
          transform="translate(65 58) scale(.76)"
          fill="#41d9bd"
        />
        <use
          href="#spark"
          transform="translate(257 27) scale(.95)"
          fill="#29cbb0"
        />
        <use
          href="#spark"
          transform="translate(271 45) scale(.48)"
          fill="#99a9ff"
        />
        <circle cx="68" cy="158" r="3.5" fill="#9ad7f8" />
        <circle cx="282" cy="146" r="2.8" fill="#81edde" />
        <path
          d="M92 106C82 -5 258 -5 248 106"
          fill="none"
          stroke="#16a8a8"
          strokeWidth="13"
        />
        <path
          d="M92 106C82 -5 258 -5 248 106"
          fill="none"
          stroke="url(#trim)"
          strokeWidth="10"
        />
        <path
          d="M99 66C117 12 219 12 241 66"
          fill="none"
          stroke="#c0fff3"
          opacity=".9"
          strokeWidth="2.6"
          strokeLinecap="round"
        />
        <use href="#ear" />
        <use href="#ear" transform="translate(340) scale(-1 1)" />
        <path
          d="M94 113 C94 68 115 43 170 43 S246 68 246 113 Q246 170 170 170 T94 113"
          fill="url(#shell)"
          stroke="#e2f7fa"
          strokeWidth="1.5"
        />
        <path
          d="M107 108 Q108 72 170 72 T233 108 Q236 149 170 149 T107 108"
          fill="#78bacb"
        />
        <path
          d="M108 109 Q109 75 170 75 T232 109 Q235 146 170 146 T108 109"
          fill="url(#glass)"
        />
        <path
          d="M117 97Q129 80 165 81"
          fill="none"
          stroke="#fff"
          strokeWidth="3"
          opacity=".24"
          strokeLinecap="round"
        />
        <g fill="#12ffcf" opacity=".6" filter="url(#glow)">
          <ellipse cx="143" cy="109" rx="7" ry="12" />
          <ellipse cx="197" cy="109" rx="7" ry="12" />
        </g>
        <g className="eyes" fill="url(#eye)">
          <rect x="137" y="97" width="12" height="23" rx="6" />
          <rect x="191" y="97" width="12" height="23" rx="6" />
        </g>
        <path
          d="M162 120q8 10 16 0"
          stroke="#82ffdf"
          strokeWidth="3.6"
          strokeLinecap="round"
          fill="none"
        />
        <g fill="#ffa5aa" opacity=".78">
          <ellipse cx="131" cy="122" rx="6" ry="2.6" />
          <ellipse cx="209" cy="122" rx="6" ry="2.6" />
        </g>
      </g>
    </svg>
  )
}
